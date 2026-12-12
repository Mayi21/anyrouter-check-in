#!/usr/bin/env python3
"""
阿里云 WAF（acw_sc__v2）纯 Python 绕过。

anyrouter.top 在未携带 WAF cookie 时会返回一段 JS 挑战页：

	<html><script>var arg1='43DEB41EEF...';...
	document.cookie='acw_sc__v2='+v+...;</script></html>

算法 = 先按 40 字符置换表还原 arg1，再与固定 key 做逐字节十六进制异或。
key 由阿里云下发，官方更换后本模块会解出错值 —— 表现是连续多次仍拿到挑战页，
此时调用方应回落到浏览器方案（见 checkin.get_waf_cookies_with_browser）。
"""

import re
import urllib.parse

import httpx

# acw_sc__v2 的 cookie 名
ACW_COOKIE_NAME = 'acw_sc__v2'

# 挑战页里 arg1 的提取规则
_ARG1_PATTERN = re.compile(r"arg1\s*=\s*'([0-9A-Fa-f]+)'")

# 置换表：arg1 的第 x 个字符，属于还原后字符串的第 (下标+1) 位
_PERMUTATION = (
	0xF,
	0x23,
	0x1D,
	0x18,
	0x21,
	0x10,
	0x1,
	0x26,
	0xA,
	0x9,
	0x13,
	0x1F,
	0x28,
	0x1B,
	0x16,
	0x17,
	0x19,
	0xD,
	0x6,
	0xB,
	0x27,
	0x12,
	0x14,
	0x8,
	0xE,
	0x15,
	0x20,
	0x1A,
	0x2,
	0x1E,
	0x7,
	0x4,
	0x11,
	0x5,
	0x3,
	0x1C,
	0x22,
	0x25,
	0xC,
	0x24,
)

# 异或用的固定 key（阿里云下发，会随版本变化）
_KEY = '3000176000856006061501533003690027800375'

# 单次请求最多解几次挑战
MAX_SOLVES = 3


def extract_acw_arg1(text: str) -> str | None:
	"""从响应体中提取 arg1；不是挑战页时返回 None。"""
	match = _ARG1_PATTERN.search(text or '')
	return match.group(1) if match else None


def solve_acw_sc__v2(arg1: str) -> str:
	"""由 arg1 算出 acw_sc__v2 的 cookie 值。"""
	if len(arg1) != len(_PERMUTATION):
		raise ValueError(f'arg1 长度异常: {len(arg1)}')

	restored = [''] * len(_PERMUTATION)
	for index, char in enumerate(arg1):
		for slot, position in enumerate(_PERMUTATION):
			if position == index + 1:
				restored[slot] = char
				break

	plain = ''.join(restored)
	limit = min(len(plain), len(_KEY))
	return ''.join(format(int(plain[i : i + 2], 16) ^ int(_KEY[i : i + 2], 16), '02x') for i in range(0, limit, 2))


def _cookie_domain(url: str) -> str:
	host = urllib.parse.urlsplit(url).hostname or ''
	return host[4:] if host.startswith('www.') else host


def request_with_waf(
	client: httpx.Client,
	method: str,
	url: str,
	*,
	max_solves: int = MAX_SOLVES,
	**kwargs,
) -> httpx.Response:
	"""发请求；若命中 WAF 挑战则自动解出 cookie 并重试。"""
	response = client.request(method, url, **kwargs)
	domain = _cookie_domain(url)

	for _ in range(max_solves):
		arg1 = extract_acw_arg1(response.text)
		if not arg1:
			return response
		try:
			value = solve_acw_sc__v2(arg1)
		except ValueError:
			# arg1 形态变了，交给调用方回落到浏览器
			return response
		client.cookies.set(ACW_COOKIE_NAME, value, domain=domain, path='/')
		response = client.request(method, url, **kwargs)

	return response


def fetch_waf_cookies(
	domain: str,
	*,
	timeout: float = 30.0,
	max_solves: int = MAX_SOLVES,
	headers: dict[str, str] | None = None,
) -> dict[str, str]:
	"""纯 HTTP 拿到 WAF cookie（acw_tc / cdn_sec_tc / acw_sc__v2）。

	解不出挑战时返回已拿到的部分 cookie，调用方据此判断是否需要回落浏览器。
	"""
	url = f'{domain.rstrip("/")}/'
	client_kwargs: dict = {'timeout': timeout, 'follow_redirects': True}
	if headers:
		client_kwargs['headers'] = headers

	try:
		with httpx.Client(**client_kwargs) as client:
			response = request_with_waf(client, 'GET', url, max_solves=max_solves)
			cookies = {cookie.name: cookie.value for cookie in client.cookies.jar}
			if extract_acw_arg1(response.text):
				return {}
			return cookies
	except httpx.HTTPError:
		# 网络层失败（代理/证书/DNS）不应让整个签到流程崩掉，交给浏览器兜底
		return {}
