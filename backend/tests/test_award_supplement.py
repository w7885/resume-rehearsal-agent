"""Explicit certificate editing sees admitted personal supplements, never JD facts."""
from types import SimpleNamespace
import unittest
from app import db
from app.agent.context import _sources_block
from app.agent.memory import ExperienceDoc
from app.agent.ports import SessionContext, SessionInfo, SourceText
from app.resume_structure import section_kinds, split_resume
import test_agent_integration
import test_api


class AwardSourceTests(unittest.TestCase):
    def test_certificate_alias_is_not_an_experience_and_preserves_original(self):
        for name in ['获奖与证书','奖项与证书','证书与奖项','资格证书','证书']:
            text=name+'\n暂未填写。'
            self.assertEqual(section_kinds([text]),['awards'])
            self.assertEqual(''.join(split_resume(text)),text)

    def test_awards_can_read_admitted_supplement_without_borrowing_other_resume_or_jd(self):
        ctx=SessionContext(session=SessionInfo(session_id='s'), sources=[
            SourceText(source_id='original',kind='resume',text='获奖与证书\n暂未填写。'),
            SourceText(source_id='certificate',kind='supplement',text='我已取得教师资格证。'),
            SourceText(source_id='job',kind='jd',text='必须取得驾驶证。'),
            SourceText(source_id='other-section',kind='resume',text='其他项目原文。')])
        doc=ExperienceDoc(experience_id='award',seq=1,kind='awards',source_ids=['original'])
        visible=_sources_block(ctx,doc)
        self.assertIn('我已取得教师资格证。',visible)
        self.assertNotIn('必须取得驾驶证',visible)
        self.assertNotIn('其他项目原文',visible)
        doc.kind='project'
        self.assertNotIn('我已取得教师资格证',_sources_block(ctx,doc))


class AwardHostTests(unittest.TestCase):
    setUp=test_api.ApiTests.setUp
    request=test_api.ApiTests.request
    version=test_api.ApiTests.version
    material=test_api.ApiTests.material
    chat=test_agent_integration.AgentIntegrationTests.chat
    send=test_agent_integration.AgentIntegrationTests.send
    analyze=test_agent_integration.AgentIntegrationTests.analyze
    conversation=test_agent_integration.AgentIntegrationTests.conversation

    def test_explicit_request_can_propose_certificate_from_current_supplement_without_writing_draft(self):
        class Client(test_agent_integration.FakeClient):
            async def decide(self,**kwargs):
                if self.proposed:return SimpleNamespace(data={'action':'finish','outcome':'completed'})
                if '类型：awards' not in kwargs['user'] or '我已取得教师资格证。' not in kwargs['user']:
                    raise AssertionError('Wrong section or missing personal supplement')
                self.proposed=True
                data=self.runtime.repo.get_session_context(self.runtime.context)
                block=data['draft']['blocks'][0]
                source=next(s for s in data['sources'] if s['text']=='我已取得教师资格证。')
                return SimpleNamespace(data={'action':'tool','tool':'propose_change','args':{
                    'operation':'replace','target':block['blockId'],'before':block['markdown'],
                    'after':'获奖与证书\n教师资格证','reason':'整理明确提供的证书','gaps':[],
                    'source_refs':[{'source_id':source['sourceId'],'source_revision':source['sourceRevision'],'quote':source['text']}]}})
        session=self.chat()
        with db.database(self.path) as connection:
            connection.execute("UPDATE sessions SET direction=?,direction_status='provided' WHERE session_id=?",('软件开发实习生',session['sessionId']))
        self.material(session,text='获奖与证书\n暂未填写。',role='resume')
        self.material(session,text='我已取得教师资格证。',role='supplement',request_id='certificate')
        before=self.conversation(session)['draft']['markdown']
        self.app.state.agent_host.client_factory=lambda runtime,budget:Client(runtime)
        user=self.send(session,'请整理获奖与证书，把已经提供的教师资格证加入这一段，不补充日期和级别。')
        events=self.analyze(session,user)
        after=self.conversation(session)
        self.assertEqual(events[-1]['payload']['outcome'],'waiting_user',events)
        self.assertEqual(after['messages'][-1]['assistant']['kind'],'change_question',after['messages'][-1])
        self.assertIn('教师资格证',after['messages'][-1]['content'])
        self.assertEqual(after['draft']['markdown'],before)
