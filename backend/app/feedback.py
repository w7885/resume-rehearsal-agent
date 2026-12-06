"""Authenticated feedback and administrator handling."""
import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import Field, field_validator
from starlette.responses import JSONResponse

from app.api import InputModel, error_response
from app.auth import current_identity
from app.db import database, transaction
from app.postgres import is_postgres
from app.feedback_privacy import cutoff, redact


router = APIRouter(prefix='/api')
Category = Literal['bug', 'suggestion', 'other']
Status = Literal['pending', 'in_progress', 'resolved']
PAGE_SIZE = 20


def clean_text(value: str) -> str:
    if '\x00' in value or any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ValueError('Invalid feedback text')
    return value.strip()


class FeedbackInput(InputModel):
    submissionId: str = Field(min_length=36, max_length=36)
    category: Category
    description: str = Field(max_length=2000)
    messageContext: 'MessageFeedbackContext | None' = None

    @field_validator('submissionId')
    @classmethod
    def clean_submission_id(cls, value):
        return str(UUID(value))

    @field_validator('description')
    @classmethod
    def clean_description(cls, value):
        value = clean_text(value)
        if not value:
            raise ValueError('Feedback description is required')
        return value


class MessageFeedbackContext(InputModel):
    sessionId: str = Field(min_length=1, max_length=128)
    messageId: str = Field(min_length=1, max_length=128)
    rating: Literal['good', 'bad']
    excerpt: str = Field(default='', max_length=1000)


FeedbackInput.model_rebuild()


class FeedbackUpdate(InputModel):
    status: Status
    note: str = Field(max_length=2000)
    revision: int = Field(ge=0, lt=2147483647)

    @field_validator('note')
    @classmethod
    def clean_note(cls, value):
        return clean_text(value)


def unavailable():
    return error_response('feedback_unavailable', '此环境暂不支持反馈。', 503)


def result(data, status=200):
    return JSONResponse(data, status_code=status, headers={'Cache-Control': 'no-store'})


def detail(connection, feedback_id):
    row = connection.execute(
        '''SELECT id, category, description, status, note, revision, created_at, submitter_email, message_context_json
           FROM user_feedback WHERE id=? AND created_at > ?''', (feedback_id, cutoff()),
    ).fetchone()
    if row is None:
        return None
    history = connection.execute(
        '''SELECT actor_id, old_status, new_status, note, changed_at
           FROM feedback_history WHERE feedback_id=? AND revision<=? ORDER BY revision DESC''',
        (feedback_id, row['revision']),
    ).fetchall()
    return {
        'id': str(row['id']), 'category': row['category'], 'description': redact(row['description']),
        'status': row['status'], 'note': redact(row['note']), 'revision': row['revision'],
        'createdAt': row['created_at'].isoformat(), 'submitterEmail': redact(row['submitter_email']),
        'messageContext': {**json.loads(row['message_context_json']),
                           'content': redact(json.loads(row['message_context_json']).get('content', ''))} if row['message_context_json'] else None,
        'history': [
            {'actorId': str(entry[0]), 'oldStatus': entry[1], 'newStatus': entry[2],
             'note': redact(entry[3]), 'changedAt': entry[4].isoformat()} for entry in history
        ],
    }


@router.post('/feedback', status_code=201)
def submit_feedback(request: Request, body: FeedbackInput):
    path = request.app.state.active_database_path
    if not is_postgres(path):
        return unavailable()
    actor = current_identity.get()
    feedback_id = str(body.submissionId)
    with database(path) as connection, transaction(connection):
        existing = connection.execute('SELECT submitter_id,category,description,message_context_json FROM user_feedback WHERE id=? AND created_at > ?', (feedback_id, cutoff())).fetchone()
        context = body.messageContext.model_dump() if body.messageContext else None
        description = redact(body.description)
        if context:
            context['excerpt'] = redact(context['excerpt'].strip())
        if existing:
            stored = json.loads(existing['message_context_json']) if existing['message_context_json'] else None
            original = {key: stored[key] for key in ('sessionId','messageId','rating')} if stored else None
            if original is not None:
                original['excerpt'] = redact(stored.get('excerpt', ''))
            if (str(existing['submitter_id']) != actor.id or existing['category'] != body.category
                    or redact(existing['description']) != description or original != context):
                return error_response('feedback_conflict', '反馈提交已冲突，请重新打开表单。', 409)
            return result({'id': feedback_id}, 201)
        if context:
            message = connection.execute('''SELECT m.content FROM messages m JOIN sessions s ON s.session_id=m.session_id
                WHERE m.session_id=? AND m.message_id=? AND m.role='assistant' AND s.owner_user_id=?''',
                (context['sessionId'],context['messageId'],actor.id)).fetchone()
            if message is None:
                return error_response('feedback_message_missing', '无法反馈这条回复，请确认会话仍然存在。', 404)
            if context['excerpt'] and context['excerpt'] not in redact(message['content']):
                return error_response('feedback_excerpt_invalid', '问题片段须选自这条回复，请重新选取或留空。', 422)
            context['content'] = context['excerpt']
            context['storageScope'] = 'excerpt'
        inserted = connection.execute(
            '''INSERT INTO user_feedback (id, submitter_id, submitter_email, category, description,message_context_json)
               VALUES (?, ?, ?, ?, ?,?) ON CONFLICT (id) DO NOTHING''',
            (feedback_id, actor.id, redact(actor.email), body.category, description,json.dumps(context,ensure_ascii=False) if context else None),
        )
        if not inserted.rowcount:
            existing = connection.execute(
                'SELECT submitter_id, category, description FROM user_feedback WHERE id=? AND created_at > ?', (feedback_id, cutoff()),
            ).fetchone()
            if (existing is None or str(existing[0]) != actor.id
                    or existing[1] != body.category or redact(existing[2]) != description or context is not None):
                return error_response('feedback_conflict', '反馈提交已冲突，请重新打开表单。', 409)
    return result({'id': feedback_id}, 201)


@router.get('/admin/feedback')
def list_feedback(request: Request, category: Category | None = None, status: Status | None = None,
                  page: Annotated[int, Query(ge=1, le=10000)] = 1):
    path = request.app.state.active_database_path
    if not is_postgres(path):
        return unavailable()
    with database(path, read_only=True) as connection:
        rows = connection.execute(
            '''SELECT id, category, left(description, 120), status, created_at FROM user_feedback
               WHERE created_at > ? AND (CAST(? AS TEXT) IS NULL OR category=?) AND (CAST(? AS TEXT) IS NULL OR status=?)
               ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?''',
            (cutoff(), category, category, status, status, PAGE_SIZE + 1, (page - 1) * PAGE_SIZE),
        ).fetchall()
    return result({'items': [
        {'id': str(row[0]), 'category': row[1], 'summary': redact(row[2]), 'status': row[3], 'createdAt': row[4].isoformat()}
        for row in rows[:PAGE_SIZE]
    ], 'hasMore': len(rows) > PAGE_SIZE})


@router.get('/admin/feedback/{feedback_id}')
def get_feedback(request: Request, feedback_id: UUID):
    path = request.app.state.active_database_path
    if not is_postgres(path):
        return unavailable()
    with database(path, read_only=True) as connection:
        data = detail(connection, str(feedback_id))
    return result(data) if data else error_response('feedback_missing', '未找到这条反馈。', 404)


@router.patch('/admin/feedback/{feedback_id}')
def update_feedback(request: Request, feedback_id: UUID, body: FeedbackUpdate):
    path = request.app.state.active_database_path
    if not is_postgres(path):
        return unavailable()
    actor = current_identity.get()
    feedback_id = str(feedback_id)
    with database(path) as connection, transaction(connection):
        row = connection.execute(
            'SELECT status, note, revision FROM user_feedback WHERE id=? AND created_at > ? FOR UPDATE', (feedback_id, cutoff()),
        ).fetchone()
        if row is None:
            return error_response('feedback_missing', '未找到这条反馈。', 404)
        if row['revision'] != body.revision:
            return error_response('feedback_stale', '这条反馈已更新，请重新读取详情后再保存。', 409)
        note = redact(body.note)
        if row['status'] != body.status or row['note'] != note:
            revision = body.revision + 1
            connection.execute(
                'UPDATE user_feedback SET status=?, note=?, revision=? WHERE id=?',
                (body.status, note, revision, feedback_id),
            )
            connection.execute(
                '''INSERT INTO feedback_history (feedback_id, revision, actor_id, old_status, new_status, note)
                   VALUES (?, ?, ?, ?, ?, ?)''',
                (feedback_id, revision, actor.id, row['status'], body.status, note),
            )
        data = detail(connection, feedback_id)
    return result(data)
