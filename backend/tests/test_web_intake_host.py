"""Default Host intake flow with actual API, SQLite, and scripted provider/model."""
import json
from types import SimpleNamespace
import unittest

import httpx

from app.db import database, transaction
from app import web_intake
import test_agent_integration as integration
import test_web_host as legacy
from test_agent_web import TEXT, proof_for
from test_web_provider import search_response, fetch_response


class IntakeClient(legacy.WebAwareClient):
    async def complete_json(self, *, system, user, run_id='test'):
        value = json.loads(user)
        if system.startswith('解析联网搜索线索'):
            self.runtime.host.goal_calls += 1
            proof = value.get('goal', '') + value.get('targetReply', '')
            return SimpleNamespace(data={'company': '构造公司' if '构造公司' in proof else '',
                'role': '工程实习' if '工程实习' in proof else '', 'direction': '',
                'location': '广州' if '广州' in proof else '深圳' if '深圳' in proof else '',
                'employment_type': '实习' if '实习' in proof else '', 'posting_id': ''})
        if system.startswith('提取公开岗位候选'):
            return SimpleNamespace(data={'candidates': [
                {'referenceId': ref['referenceId'], 'company': '构造公司', 'role': '工程实习',
                 'location': '广州' if '广州' in ref['content'] else '',
                 'employmentType': '实习' if '实习' in ref['content'] else ''} for ref in value['references'][:3]]})
        return await super().complete_json(system=system, user=user, run_id=run_id)


class IntakeHostTests(unittest.TestCase):
    setUp = integration.AgentIntegrationTests.setUp
    request = integration.AgentIntegrationTests.request
    version = integration.AgentIntegrationTests.version
    chat = integration.AgentIntegrationTests.chat
    material = integration.AgentIntegrationTests.material
    send = integration.AgentIntegrationTests.send
    analyze = integration.AgentIntegrationTests.analyze
    conversation = integration.AgentIntegrationTests.conversation
    count = integration.AgentIntegrationTests.count

    def ready(self, *, direction='构造公司 广州 工程实习 实习', with_jd=False, search_override=None):
        session = self.chat()
        self.material(session, text='技能：熟悉Python。', role='resume')
        if with_jd:
            self.material(session, text='构造公司工程实习JD\n岗位职责：负责接口开发与维护并完成必要测试。\n岗位要求：熟悉Python和HTTP，能够阅读代码并协作。', role='jd', request_id='jd')
        with database(self.path) as c, transaction(c):
            c.execute('UPDATE sessions SET direction=?,direction_status=? WHERE session_id=?',
                      (direction or '待确认求职方向', 'provided' if direction else 'pending', session['sessionId']))
        self.request('PATCH', f"/api/sessions/{session['sessionId']}/web-settings",
            data={'requestId': 'enable', 'enabled': True, 'expectedWebSettingsRevision': 1})
        self.host = self.app.state.agent_host
        self.host.goal_calls = 0
        self.host.assessment_calls = 0
        self.host.decide_contexts = []
        self.host.client_factory = lambda runtime, budget: IntakeClient(runtime)
        self.sent = []
        from app.web_provider import VolcWebClient, WebSettings
        from app.web_search import WebSearchService
        from test_web_provider import public_resolver
        def provider(request):
            self.sent.append(json.loads(request.content))
            if search_override and request.url.path.endswith('/global_search'):
                result = search_override(request)
                if result is not None:
                    return httpx.Response(200, json=result)
            result = fetch_response(url=json.loads(request.content)['Url'], text=TEXT) if request.url.path.endswith('/fetch') else search_response(TEXT)
            return httpx.Response(200, json=result)
        settings = WebSettings('synthetic-key', True, True)
        client = VolcWebClient(settings, transport=httpx.MockTransport(provider), resolver=public_resolver)
        self.host.web_service_factory = lambda runtime: WebSearchService(runtime.repo, settings, client=client)
        return session

    def user_turn(self, session, text, key, reply=None):
        args = {'request_id': key}
        if reply:
            args['replyToMessageId'] = reply
        user = self.send(session, text, **args)
        events = self.analyze(session, user, key)
        self.assertNotEqual(events[-1]['payload']['outcome'], 'agent_failed', events)
        return user

    def test_discovery_failure_and_empty_results_have_distinct_messages(self):
        from unittest.mock import AsyncMock, patch
        cases = [('failed', 'provider_network_error', '网络连接失败'),
                 ('failed', 'provider_timeout', '响应超时'),
                 ('limited', 'budget_exhausted', '预算限制'),
                 ('unavailable', 'web_unavailable', '未配置或未启用'),
                 ('empty', '', '本次搜索未取得可核对的候选')]
        for status, code, phrase in cases:
            with self.subTest(code=code):
                session = self.ready()
                with patch('app.web_search.WebSearchService.discover', new=AsyncMock(
                        return_value={'status': status, 'code': code, 'references': []})):
                    self.user_turn(session, '重试联网', 'result-' + status + code)
                content = self.conversation(session)['messages'][-1]['content']
                self.assertIn(phrase, content)
                self.assertEqual(self.sent, [])
                self.assertEqual(self.count('suggestions'), 0)

    def test_explore_waits_for_choice_before_any_section_announcement(self):
        session = self.ready()
        self.user_turn(session, '请按目标岗位整理技能。', 'explore')
        value = self.conversation(session)
        prompt = value['messages'][-1]
        self.assertEqual(prompt['assistant']['kind'], 'question', value)
        self.assertIn('候选', prompt['content'])
        self.assertFalse(any('现在进入' in m['content'] for m in value['messages']))
        self.assertEqual(self.count('suggestions'), 0)
        self.assertEqual(len(self.sent), 1)

    def test_timeout_followup_keeps_retry_guidance_and_explicit_retry_reuses_query(self):
        attempts = []

        def timeout_once(request):
            attempts.append(request)
            if len(attempts) == 1:
                raise httpx.ReadTimeout('synthetic', request=request)

        session = self.ready(search_override=timeout_once)
        self.user_turn(session, '请按目标岗位整理技能。', 'timeout')
        prompt = self.conversation(session)['messages'][-1]
        self.assertIn('响应超时', prompt['content'])
        self.user_turn(session, '我在项目里写过接口。', 'more', prompt['messageId'])
        content = self.conversation(session)['messages'][-1]['content']
        self.assertIn('响应超时', content)
        self.assertIn('重试联网', content)
        self.assertEqual(len(self.sent), 1)
        self.user_turn(session, '重试联网', 'retry')
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.sent[0]['Query'], '构造公司 工程实习 广州 实习 招聘 岗位职责 任职要求')
        self.assertEqual(self.sent[0]['Query'], self.sent[1]['Query'])
        prompt = self.conversation(session)['messages'][-1]
        self.assertIn('来源：https://example.com/jobs/1', prompt['content'])
        self.assertEqual(self.count('suggestions'), 0)
        before = self.conversation(session)['draft']['markdown']
        self.user_turn(session, '1', 'select', prompt['messageId'])
        self.assertEqual(self.sent[2]['Url'], 'https://example.com/jobs/1')
        self.assertEqual(self.conversation(session)['draft']['markdown'], before)

    def test_list_only_search_explains_that_results_were_filtered(self):
        session = self.ready(search_override=lambda _: search_response(TEXT, 'https://example.com/zhaopin/'))
        self.user_turn(session, '请按目标岗位整理技能。', 'list-only')
        content = self.conversation(session)['messages'][-1]['content']
        self.assertIn('搜索已完成', content)
        self.assertIn('返回的页面未能核对为具体岗位', content)
        self.assertNotIn('候选编号', content)
        self.assertEqual(len(self.sent), 1)

    def test_retry_after_changed_goal_does_not_reuse_previous_city(self):
        def no_shenzhen_candidates(request):
            if '深圳' in json.loads(request.content)['Query']:
                return {'ResponseMetadata': {}, 'Result': {'TotalDocCount': 0}}

        session = self.ready(search_override=no_shenzhen_candidates)
        self.user_turn(session, '请按目标岗位整理技能。', 'guangzhou')
        self.assertIn('候选编号', self.conversation(session)['messages'][-1]['content'])
        self.user_turn(session, '目标：构造公司 深圳 工程实习 实习', 'shenzhen')
        self.assertIn('未取得可核对的候选', self.conversation(session)['messages'][-1]['content'])
        with database(self.path) as c:
            self.assertEqual(web_intake.load(c, session['sessionId'])['candidates'], [])
        self.user_turn(session, '重试联网', 'retry-shenzhen')
        self.assertEqual(len(self.sent), 3)
        self.assertIn('广州', self.sent[0]['Query'])
        self.assertIn('深圳', self.sent[1]['Query'])
        self.assertNotIn('广州', self.sent[1]['Query'])
        self.assertEqual(self.sent[1]['Query'], self.sent[2]['Query'])

    def test_choice_fetches_body_and_reaches_separate_citations(self):
        session = self.ready()
        self.user_turn(session, '请按目标岗位整理技能。', 'explore')
        prompt = self.conversation(session)['messages'][-1]
        self.user_turn(session, '1', 'choose', prompt['messageId'])
        value = self.conversation(session)
        self.assertEqual(value['messages'][-1]['assistant']['kind'], 'change_question', value)
        self.assertTrue(value['messages'][-1]['assistant']['externalReferences'])
        self.assertEqual(len(self.sent), 2)
        messages = [m['content'] for m in value['messages']]
        self.assertLess(next(i for i,t in enumerate(messages) if '已核对：' in t), len(messages) - 1)
        self.assertFalse(any(t.startswith('现在进入') for t in messages))
        with database(self.path) as c:
            self.assertEqual(web_intake.load(c, session['sessionId'])['phase'], 'ready')

    def test_direct_jd_link_fetches_before_target_extraction_and_continues(self):
        session = self.ready(direction='')
        self.user_turn(session, 'https://example.com/jobs/7615250934607792437', 'link')
        value = self.conversation(session)
        self.assertEqual(self.host.goal_calls, 0)
        self.assertEqual(len(self.sent), 1)
        self.assertIn('Url', self.sent[0])
        self.assertEqual(value['messages'][-1]['assistant']['kind'], 'change_question', value)
        self.assertTrue(value['messages'][-1]['assistant']['externalReferences'])

    def test_complete_jd_uses_existing_material_without_search(self):
        session = self.ready(with_jd=True)
        self.user_turn(session, '请按目标岗位整理技能。', 'provided')
        self.assertEqual(self.sent, [])
        self.assertEqual(self.host.goal_calls, 0)

    def test_company_only_asks_direction_without_section_announcement(self):
        session = self.ready(direction='构造公司')
        self.user_turn(session, '想看这家公司的岗位。', 'company')
        value = self.conversation(session)
        self.assertIn('哪类岗位', value['messages'][-1]['content'])
        self.assertFalse(any('现在进入' in m['content'] for m in value['messages']))
        self.assertEqual(self.sent, [])

    def test_unselected_continue_never_modifies_or_refetches(self):
        session = self.ready()
        self.user_turn(session, '请按目标岗位整理技能。', 'explore')
        prompt = self.conversation(session)['messages'][-1]
        self.user_turn(session, '继续', 'ambiguous', prompt['messageId'])
        self.assertIn('候选编号', self.conversation(session)['messages'][-1]['content'])
        self.assertEqual(self.count('suggestions'), 0)
        self.assertEqual(len(self.sent), 1)

    def test_generic_choice_keeps_draft_and_proceeds_without_fetch(self):
        session = self.ready()
        self.user_turn(session, '请按目标岗位整理技能。', 'explore')
        prompt = self.conversation(session)['messages'][-1]
        self.user_turn(session, '通用修改', 'generic', prompt['messageId'])
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.conversation(session)['messages'][-1]['assistant']['kind'], 'change_question')

    def test_bare_decline_defers_without_repeating_target_question(self):
        session = self.ready()
        self.user_turn(session, '请按目标岗位整理技能。', 'explore')
        prompt = self.conversation(session)['messages'][-1]
        self.user_turn(session, '不查了', 'decline', prompt['messageId'])
        self.assertEqual(len(self.sent), 1)
        with database(self.path) as c:
            self.assertEqual(web_intake.load(c, session['sessionId'])['phase'], 'deferred')
        self.assertNotIn('哪类岗位', self.conversation(session)['messages'][-1]['content'])

    def test_duplicate_source_is_deduped_instead_of_failing(self):
        class DuplicateSourceClient(IntakeClient):
            async def complete_json(self, *, system, user, run_id='test'):
                if system.startswith('提取公开岗位候选'):
                    ref = json.loads(user)['references'][0]
                    return SimpleNamespace(data={'candidates': [
                        {'referenceId': ref['referenceId'], 'company': '构造公司',
                         'role': '工程实习生', 'location': '广州', 'employmentType': '实习'},
                        {'referenceId': ref['referenceId'], 'company': '构造公司',
                         'role': '工程实习', 'location': '广州', 'employmentType': '实习'}]})
                return await super().complete_json(system=system, user=user, run_id=run_id)
        session = self.ready()
        self.host.client_factory = lambda runtime, budget: DuplicateSourceClient(runtime)
        self.user_turn(session, '请按目标岗位整理技能。', 'explore')
        value = self.conversation(session)
        self.assertIn('候选', value['messages'][-1]['content'])
        with database(self.path) as c:
            self.assertEqual(len(web_intake.load(c, session['sessionId'])['candidates']), 1)

    def test_list_and_aggregate_pages_are_not_offered_as_candidates(self):
        from app.web_intake_host import _list_page_url
        for url in ('https://m.liepin.com/s/82f59e87ee8339d7ff62799a89f31fb4/pn6/',
                    'https://m.liepin.com/zpxiaoshougang/',
                    'https://m.58.com/w/ppezw1020/',
                    'https://www.zhaopin.com/sou/jl636/kwHM2LS0JK0Q6IEL2O/p1',
                    'https://m.zhipin.com/zhaopin/cf9516b9b794444003B50tW4EA~~/',
                    'https://www.shixiseng.com/interns?keyword=x'):
            self.assertTrue(_list_page_url(url), url)
        for url in ('https://m.zhaopin.com/jobs/CC560902920J40775926606.htm',
                    'https://msearch.51job.com/jobs/wuxi-xsq/174019992.html',
                    'https://www.zhipin.com/job_detail/a99cf9190b2671a81Hx52tW_F1BT.html',
                    'https://zhaopin.meituan.com/m/position/detail?jobUnionId=1',
                    'https://www.shixiseng.com/intern/inn_abc123',
                    'https://example.com/jobs/1'):
            self.assertFalse(_list_page_url(url), url)

    def test_unclear_list_row_does_not_abort_the_candidate_batch(self):
        # 列表页的岗位行常缺公司名；模型偶尔仍会列出，不能让一条坏候选作废整批。
        class MixedClient(IntakeClient):
            async def complete_json(self, *, system, user, run_id='test'):
                if system.startswith('提取公开岗位候选'):
                    ref = json.loads(user)['references'][0]
                    return SimpleNamespace(data={'candidates': [
                        {'referenceId': ref['referenceId'], 'company': '', 'role': '销售代表',
                         'location': '广州', 'employmentType': ''},
                        {'referenceId': ref['referenceId'], 'company': '构造公司', 'role': '工程实习',
                         'location': '广州', 'employmentType': '实习'}]})
                return await super().complete_json(system=system, user=user, run_id=run_id)
        session = self.ready()
        self.host.client_factory = lambda runtime, budget: MixedClient(runtime)
        self.user_turn(session, '请按目标岗位整理技能。', 'explore')
        value = self.conversation(session)
        self.assertIn('候选', value['messages'][-1]['content'])
        self.assertNotIn('本次联网读取或核对未完成', value['messages'][-1]['content'])
        with database(self.path) as c:
            state = web_intake.load(c, session['sessionId'])
        self.assertEqual(len(state['candidates']), 1)
        self.assertEqual(state['candidates'][0]['company'], '构造公司')

    def test_overlong_candidate_label_is_dropped_not_aborting_batch(self):
        # 英文页面抽出的岗位名常超 80 字；坏候选逐条丢弃，不能让整批联网失败。
        long_role = '生命科学研发实习生' * 12
        class OverlongRoleClient(IntakeClient):
            async def complete_json(self, *, system, user, run_id='test'):
                if system.startswith('提取公开岗位候选'):
                    ref = json.loads(user)['references'][0]
                    return SimpleNamespace(data={'candidates': [
                        {'referenceId': ref['referenceId'], 'company': '构造公司', 'role': long_role,
                         'location': '广州', 'employmentType': '实习'},
                        {'referenceId': ref['referenceId'], 'company': '构造公司', 'role': '工程实习',
                         'location': '广州', 'employmentType': '实习'}]})
                return await super().complete_json(system=system, user=user, run_id=run_id)
        session = self.ready(search_override=lambda _: search_response(TEXT + '\n' + long_role))
        self.host.client_factory = lambda runtime, budget: OverlongRoleClient(runtime)
        self.user_turn(session, '请按目标岗位整理技能。', 'overlong')
        value = self.conversation(session)
        self.assertIn('候选编号', value['messages'][-1]['content'])
        self.assertNotIn('本次联网读取或核对未完成', value['messages'][-1]['content'])
        with database(self.path) as c:
            state = web_intake.load(c, session['sessionId'])
        self.assertEqual([c['role'] for c in state['candidates']], ['工程实习'])

    def test_candidate_extraction_tolerates_echoed_type_field(self):
        class EchoTypeClient(IntakeClient):
            async def complete_json(self, *, system, user, run_id='test'):
                if system.startswith('提取公开岗位候选'):
                    normal = await super().complete_json(system=system, user=user, run_id=run_id)
                    return SimpleNamespace(data={'type': 'json_object', **normal.data})
                return await super().complete_json(system=system, user=user, run_id=run_id)
        session = self.ready()
        self.host.client_factory = lambda runtime, budget: EchoTypeClient(runtime)
        self.user_turn(session, '请按目标岗位整理技能。', 'explore')
        value = self.conversation(session)
        self.assertIn('候选', value['messages'][-1]['content'])
        self.assertEqual(len(self.sent), 1)

    def test_bare_direction_answer_is_searched_without_model_fields(self):
        session = self.ready(direction='')
        self.user_turn(session, '找岗位', 'ask-direction')
        prompt = self.conversation(session)['messages'][-1]
        self.assertIn('哪类岗位', prompt['content'])
        self.user_turn(session, 'Python后端开发实习生', 'answer', prompt['messageId'])
        value = self.conversation(session)
        self.assertEqual(len(self.sent), 1)
        self.assertIn('候选', value['messages'][-1]['content'])

    def test_direction_reply_is_used_without_repeating_company_question(self):
        session = self.ready(direction='构造公司')
        self.user_turn(session, '想找岗位。', 'company')
        prompt = self.conversation(session)['messages'][-1]
        self.user_turn(session, '工程实习', 'direction', prompt['messageId'])
        self.assertEqual(len(self.sent), 1)
        self.assertIn('候选', self.conversation(session)['messages'][-1]['content'])
        self.assertEqual(self.count('suggestions'), 0)

    def test_replaying_same_turn_does_not_repeat_search_or_candidate_models(self):
        session = self.ready()
        user = self.user_turn(session, '请按目标岗位整理技能。', 'explore')
        counts = (len(self.sent), self.host.goal_calls, self.host.assessment_calls)
        self.analyze(session, user, 'explore')
        self.assertEqual((len(self.sent), self.host.goal_calls, self.host.assessment_calls), counts)

    def test_failed_link_recovery_stops_without_substituting_similar_job(self):
        session = self.ready()
        template = self.host.web_service_factory(SimpleNamespace(repo=self.app.state.business_service.repository))
        def failing_link(request):
            payload = json.loads(request.content)
            self.sent.append(payload)
            body = fetch_response(url=payload['Url'], code=404) if 'Url' in payload else search_response(TEXT)
            return httpx.Response(200, json=body)
        template.client.transport = httpx.MockTransport(failing_link)
        self.host.web_service_factory = lambda runtime: template
        self.user_turn(session, 'https://example.com/jobs/7615250934607792437', 'failed-link')
        value = self.conversation(session)
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.sent[1]['Query'], 'site:example.com 7615250934607792437')
        self.assertIn('不会用相似岗位替代', value['messages'][-1]['content'])
        self.assertEqual(self.count('suggestions'), 0)
        self.assertFalse(any('现在进入' in m['content'] for m in value['messages']))

    def test_chinese_choice_is_explicit_and_does_not_become_personal_fact(self):
        session = self.ready()
        self.user_turn(session, '请按目标岗位整理技能。', 'explore')
        prompt = self.conversation(session)['messages'][-1]
        self.user_turn(session, '第一个', 'choose', prompt['messageId'])
        self.assertEqual(self.conversation(session)['messages'][-1]['assistant']['kind'], 'change_question')
        with database(self.path) as c:
            self.assertFalse(c.execute("SELECT 1 FROM source_blocks WHERE session_id=? AND role='supplement' AND text='第一个'",
                                       (session['sessionId'],)).fetchone())

    def test_unbound_ordinary_text_keeps_candidate_state(self):
        session = self.ready()
        self.user_turn(session, '请按目标岗位整理技能。', 'explore')
        self.user_turn(session, '帮我看看简历', 'ordinary')
        value = self.conversation(session)
        with database(self.path) as c:
            state = web_intake.load(c, session['sessionId'])
        self.assertEqual(state['phase'], 'awaiting_selection')
        self.assertIsNone(state['selectedCandidateId'])
        # 普通输入不再被重问候选；常规路由可能按已给方向再查一次岗位，但不会读取候选正文。
        self.assertNotIn('候选编号', value['messages'][-1]['content'])
        self.assertFalse(any('Url' in request for request in self.sent))

    def test_unbound_segment_word_selects_without_switching_experience(self):
        session = self.ready()
        self.user_turn(session, '请按目标岗位整理技能。', 'explore')
        self.user_turn(session, '第一段', 'segment')
        self.assertEqual(len(self.sent), 2)
        with database(self.path) as c:
            self.assertEqual(web_intake.load(c, session['sessionId'])['phase'], 'ready')

    def test_single_candidate_yes_is_not_swallowed_by_social_router(self):
        session = self.ready()
        self.user_turn(session, '请按目标岗位整理技能。', 'explore')
        prompt = self.conversation(session)['messages'][-1]
        class MustNotRouteChoice(IntakeClient):
            async def route(self, **kwargs):
                raise AssertionError('A bound candidate answer must bypass experience routing')
        self.host.client_factory = lambda runtime, budget: MustNotRouteChoice(runtime)
        self.user_turn(session, '是的', 'yes', prompt['messageId'])
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.conversation(session)['messages'][-1]['assistant']['kind'], 'change_question')
