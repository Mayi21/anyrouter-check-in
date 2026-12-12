"""WAF 绕过与 PAT 签到路径的单元测试。"""

import httpx
import pytest

from utils.config import AccountConfig, mask_secret
from utils.waf import _KEY, _PERMUTATION, extract_acw_arg1, solve_acw_sc__v2

# 2026-12-12 从 anyrouter.top 实际抓到的挑战页样本
REAL_ARG1 = '43DEB41EEF735653D09C579C4DAF1938E8BC9D7C'
REAL_SOLVED = '6b1cf42dfe16aa7f4352719d558e501efc5f8a49'


def test_solve_acw_sc__v2_known_sample():
	assert solve_acw_sc__v2(REAL_ARG1) == REAL_SOLVED


def test_solve_acw_sc__v2_rejects_bad_length():
	with pytest.raises(ValueError):
		solve_acw_sc__v2('ABCD')


def test_extract_acw_arg1():
	challenge = f"<html><script>var arg1='{REAL_ARG1}';(function(){{}})</script></html>"
	assert extract_acw_arg1(challenge) == REAL_ARG1
	assert extract_acw_arg1('{"success":true}') is None
	assert extract_acw_arg1('') is None


def test_solver_output_shape():
	solved = solve_acw_sc__v2(REAL_ARG1)
	assert len(solved) == len(_KEY)
	assert int(solved, 16) >= 0
	assert len(_PERMUTATION) == len(REAL_ARG1)


def test_mask_secret():
	assert mask_secret('nap_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa') == 'nap_aa...aaaa'
	assert mask_secret('short') == '***'
	assert mask_secret(None) == '(empty)'


def test_account_config_reads_top_level_token():
	account = AccountConfig.from_dict({'name': '主号', 'access_token': ' nap_abc '}, 0)

	assert account.access_token == 'nap_abc'
	assert account.has_access_token() is True
	assert account.cookies is None


def test_account_config_lifts_token_out_of_cookies():
	account = AccountConfig.from_dict({'cookies': {'access_token': 'nap_abc', 'acw_tc': 'x'}}, 0)

	assert account.access_token == 'nap_abc'
	# 兼容路径不能把 PAT 当 cookie 留下来
	assert account.cookies == {'acw_tc': 'x'}


def test_account_config_prefers_explicit_token_over_legacy_cookie():
	account = AccountConfig.from_dict(
		{'access_token': 'nap_top', 'cookies': {'pat': 'nap_cookie'}},
		0,
	)

	assert account.access_token == 'nap_top'


def test_account_config_auth_flags():
	legacy = AccountConfig.from_dict({'cookies': {'session': 'abc'}, 'api_user': 'u1'}, 0)
	password = AccountConfig.from_dict({'email': 'a@b.com', 'password': 'x'}, 0)

	assert legacy.has_access_token() is False
	assert legacy.has_cookies() is True
	assert password.has_login_credentials() is True


def test_request_with_waf_solves_challenge_then_succeeds():
	"""挑战 -> 解出 cookie -> 重试成功，全程不碰浏览器。"""
	from utils.waf import request_with_waf

	challenge = f"<html><script>var arg1='{REAL_ARG1}';</script></html>"
	calls = []

	def handler(request: httpx.Request) -> httpx.Response:
		calls.append(request.headers.get('cookie', ''))
		if solved in request.headers.get('cookie', ''):
			return httpx.Response(200, json={'success': True})
		return httpx.Response(200, text=challenge)

	solved = REAL_SOLVED
	transport = httpx.MockTransport(handler)
	with httpx.Client(transport=transport) as client:
		response = request_with_waf(client, 'GET', 'https://anyrouter.top/api/user/checkin')

	assert response.json() == {'success': True}
	assert len(calls) == 2  # 第一次被拦，解完 cookie 后重试


def test_request_with_waf_gives_up_when_arg1_shape_changes():
	from utils.waf import request_with_waf

	transport = httpx.MockTransport(
		lambda request: httpx.Response(200, text="<html>var arg1='AB';</html>"),
	)
	with httpx.Client(transport=transport) as client:
		response = request_with_waf(client, 'GET', 'https://anyrouter.top/api/user/checkin')

	# 解不出来时把原始响应交还调用方，由它决定回落浏览器
	assert 'arg1' in response.text
