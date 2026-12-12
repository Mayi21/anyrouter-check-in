#!/usr/bin/env python3
"""
AnyRouter.top 自动签到脚本
"""

import asyncio
import hashlib
import json
import os
import sys
from datetime import datetime

if hasattr(sys.stdout, 'reconfigure'):
	sys.stdout.reconfigure(line_buffering=True)
if hasattr(sys.stderr, 'reconfigure'):
	sys.stderr.reconfigure(line_buffering=True)

import httpx
from dotenv import load_dotenv

from utils.browser import (
	BrowserLoginResult,
	has_session_cookie,
	is_logged_in,
	launch_login_context,
	load_browser_login_settings,
	login_with_email_form,
	navigate_login_page,
	prepare_browser_page,
	save_login_screenshot,
	take_pending_screenshots,
	verify_browser_login,
	wait_for_waf_ready,
)
from utils.config import AccountConfig, AppConfig, load_accounts_config, mask_secret
from utils.debug import debug_print, is_debug_enabled
from utils.notify import notify
from utils.proxy import get_playwright_proxy, get_proxy_server
from utils.waf import fetch_waf_cookies

load_dotenv()

BALANCE_HASH_FILE = 'balance_hash.txt'


def load_balance_hash():
	"""加载余额hash"""
	try:
		if os.path.exists(BALANCE_HASH_FILE):
			with open(BALANCE_HASH_FILE, 'r', encoding='utf-8') as f:
				return f.read().strip()
	except Exception:  # nosec B110
		pass
	return None


def save_balance_hash(balance_hash):
	"""保存余额hash"""
	try:
		with open(BALANCE_HASH_FILE, 'w', encoding='utf-8') as f:
			f.write(balance_hash)
	except Exception as e:
		print(f'Warning: Failed to save balance hash: {e}')


def generate_balance_hash(balances):
	"""生成余额数据的hash"""
	simple_balances = (
		{k: {'quota': v.get('quota'), 'used': v.get('used')} for k, v in balances.items()} if balances else {}
	)
	balance_json = json.dumps(simple_balances, sort_keys=True, separators=(',', ':'))
	return hashlib.sha256(balance_json.encode('utf-8')).hexdigest()[:16]


def load_jiubanai_accounts():
	"""从环境变量加载 jiubanai 账号配置"""
	accounts_str = os.getenv('JIUBANAI_ACCOUNTS')
	if not accounts_str:
		return None

	try:
		accounts_data = json.loads(accounts_str)

		# 检查是否为数组格式
		if not isinstance(accounts_data, list):
			print('ERROR: jiubanai account configuration must use array format [{}]')
			return None

		# 验证账号数据格式
		for i, account in enumerate(accounts_data):
			if not isinstance(account, dict):
				print(f'ERROR: jiubanai Account {i + 1} configuration format is incorrect')
				return None
			if 'cookies' not in account or 'veloera_user' not in account:
				print(f'ERROR: jiubanai Account {i + 1} missing required fields (cookies, veloera_user)')
				return None

		return accounts_data
	except Exception as e:
		print(f'ERROR: jiubanai account configuration format is incorrect: {e}')
		return None


def load_baozi_accounts():
	"""从环境变量加载 baozi 账号配置"""
	accounts_str = os.getenv('BAOZI_ACCOUNTS')
	if not accounts_str:
		return None

	try:
		accounts_data = json.loads(accounts_str)

		# 检查是否为数组格式
		if not isinstance(accounts_data, list):
			print('ERROR: baozi account configuration must use array format [{}]')
			return None

		# 验证账号数据格式
		for i, account in enumerate(accounts_data):
			if not isinstance(account, dict):
				print(f'ERROR: baozi Account {i + 1} configuration format is incorrect')
				return None
			if 'cookies' not in account:
				print(f'ERROR: baozi Account {i + 1} missing required field (cookies)')
				return None

		return accounts_data
	except Exception as e:
		print(f'ERROR: baozi account configuration format is incorrect: {e}')
		return None


def parse_cookies(cookies_data):
	"""解析 cookies 数据"""
	if isinstance(cookies_data, dict):
		return cookies_data

	if isinstance(cookies_data, str):
		cookies_dict = {}
		for cookie in cookies_data.split(';'):
			if '=' in cookie:
				key, value = cookie.strip().split('=', 1)
				cookies_dict[key] = value
		return cookies_dict
	return {}


async def get_waf_cookies_with_browser(
	account_name: str,
	login_url: str,
	required_cookies: list[str],
	*,
	use_proxy: bool = False,
):
	"""使用浏览器获取 WAF cookies"""
	print(f'[PROCESSING] {account_name}: Starting browser to get WAF cookies...')

	try:
		from cloakbrowser import launch_async
	except ModuleNotFoundError:
		print(f'[FAILED] {account_name}: 浏览器兜底需要 cloakbrowser，请执行 `uv sync --extra browser` 后重试')
		return None

	launch_kwargs: dict = {'headless': True}
	proxy = get_playwright_proxy(use_proxy=use_proxy)
	if proxy:
		launch_kwargs['proxy'] = proxy
	browser = await launch_async(**launch_kwargs)

	try:
		page = await browser.new_page()
		await prepare_browser_page(page)
		print(f'[PROCESSING] {account_name}: Access login page to get initial cookies...')

		await page.goto(login_url, wait_until='domcontentloaded')
		await wait_for_waf_ready(page)

		cookies = await page.context.cookies()

		waf_cookies = {}
		for cookie in cookies:
			cookie_name = cookie.get('name')
			cookie_value = cookie.get('value')
			if cookie_name in required_cookies and cookie_value is not None:
				waf_cookies[cookie_name] = cookie_value

		print(f'[INFO] {account_name}: Got {len(waf_cookies)} WAF cookies')

		missing_cookies = [c for c in required_cookies if c not in waf_cookies]

		if missing_cookies:
			print(f'[FAILED] {account_name}: Missing WAF cookies: {missing_cookies}')
			await browser.close()
			return None

		print(f'[SUCCESS] {account_name}: Successfully got all WAF cookies')
		await browser.close()
		return waf_cookies

	except Exception as e:
		print(f'[FAILED] {account_name}: Error occurred while getting WAF cookies: {e}')
		await browser.close()
		return None


async def login_with_credentials(
	account_name: str,
	provider_config,
	provider_name: str,
	email: str,
	password: str,
) -> BrowserLoginResult | None:
	"""使用邮箱密码通过浏览器登录，返回 cookies 与拦截到的 api user id。"""
	print(f'[PROCESSING] {account_name}: Logging in with email/password...')

	login_url = f'{provider_config.domain}{provider_config.login_path}'
	settings = load_browser_login_settings(
		account_name,
		provider_name,
		persist_profile=provider_config.persist_profile,
	)
	timeout_ms = settings.wait_timeout_ms

	debug_print(
		f'[INFO] {account_name}: Browser profile={settings.profile_dir}, '
		f'persist={settings.persist_profile}, headless={settings.headless}, '
		f'humanize={settings.humanize}, timeout={timeout_ms}ms'
	)

	print(
		f'[INFO] {account_name}: Provider proxy={"enabled" if provider_config.use_proxy else "disabled"} '
		f'({provider_name})'
	)

	try:
		context = await launch_login_context(settings, use_proxy=provider_config.use_proxy)
	except Exception as e:
		print(f'[FAILED] {account_name}: Browser launch failed: {e}')
		return None

	page = None
	try:
		page = await context.new_page()
		await prepare_browser_page(page)
		await navigate_login_page(
			page,
			login_url,
			timeout_ms,
			provider=provider_name,
			account_name=account_name,
		)

		if not await is_logged_in(page):
			if await has_session_cookie(page):
				print(f'[WARN] {account_name}: Stale session cookie on login page, forcing email login')
			await save_login_screenshot(page, provider_name, account_name, 'before-email-login')
			await login_with_email_form(
				page,
				email,
				password,
				timeout_ms,
				provider=provider_name,
				account_name=account_name,
			)
		else:
			print(f'[INFO] {account_name}: Browser profile already logged in')

		console_url = f'{provider_config.domain}/console'
		user_profile = await verify_browser_login(page, console_url, timeout_ms)
		if not user_profile:
			cookies = await context.cookies()
			cookie_names = [c.get('name') for c in cookies if c.get('name')]
			print(f'[FAILED] {account_name}: Login failed - /api/user/self not verified')
			debug_print(f'[INFO] {account_name}: Current URL: {page.url}')
			debug_print(f'[INFO] {account_name}: Got cookies: {cookie_names}')
			await save_login_screenshot(page, provider_name, account_name, 'not-authenticated')
			await context.close()
			return None

		cookies = await context.cookies()
		all_cookies = {
			cookie.get('name'): cookie.get('value') for cookie in cookies if cookie.get('name') and cookie.get('value')
		}
		api_user = str(user_profile['id']) if user_profile.get('id') is not None else None

		success_msg = f'[SUCCESS] {account_name}: Login successful, got {len(all_cookies)} cookies'
		if is_debug_enabled() and api_user:
			success_msg += f', api_user={api_user}'
		print(success_msg)
		await context.close()
		return BrowserLoginResult(cookies=all_cookies, api_user=api_user)

	except Exception as e:
		print(f'[FAILED] {account_name}: Error during login: {e}')
		if page is not None:
			await save_login_screenshot(page, provider_name, account_name, 'login-error')
		await context.close()
		return None


def get_user_info(client, headers, user_info_url: str):
	"""获取用户信息"""
	try:
		response = client.get(user_info_url, headers=headers, timeout=30)

		if response.status_code == 200:
			data = response.json()
			if data.get('success'):
				user_data = data.get('data', {})
				quota = round(user_data.get('quota', 0) / 500000, 2)
				used_quota = round(user_data.get('used_quota', 0) / 500000, 2)
				return {
					'success': True,
					'quota': quota,
					'used_quota': used_quota,
					'display': f':money: Current balance: ${quota}, Used: ${used_quota}',
				}
		return {'success': False, 'error': f'Failed to get user info: HTTP {response.status_code}'}
	except Exception as e:
		return {'success': False, 'error': f'Failed to get user info: {str(e)[:50]}...'}


async def ensure_waf_cookies(account_name: str, provider_config) -> dict | None:
	"""拿到签到所需的 WAF cookies。

	优先用纯 HTTP 解 acw_sc__v2（约 0.2 秒）；解不出或缺少必需 cookie 时，
	回落到浏览器方案。provider 不需要 WAF 时返回空字典。
	"""
	if not provider_config.needs_waf_cookies():
		print(f'[INFO] {account_name}: Bypass WAF not required')
		return {}

	waf_cookies = fetch_waf_cookies(provider_config.domain)
	required = list(provider_config.waf_cookie_names or [])

	if waf_cookies:
		missing = [name for name in required if name not in waf_cookies]
		if not missing:
			print(f'[INFO] {account_name}: WAF cookies solved over plain HTTP ({len(waf_cookies)} cookies)')
			return waf_cookies
		print(f'[WARN] {account_name}: Plain-HTTP WAF solve missing {missing}, falling back to browser')
	else:
		print(f'[WARN] {account_name}: Plain-HTTP WAF solve failed (algorithm may be rotated), falling back to browser')

	login_url = f'{provider_config.domain}{provider_config.login_path}'
	waf_cookies = await get_waf_cookies_with_browser(
		account_name,
		login_url,
		required,
		use_proxy=provider_config.use_proxy,
	)
	if not waf_cookies:
		print(f'[FAILED] {account_name}: Unable to get WAF cookies')
		return None
	return dict(waf_cookies)


ALREADY_CHECKED_IN_KEYWORDS = (
	'已经签到',
	'已签到',
	'重复签到',
	'already checked',
	'already signed',
	'check-in already',
)


def _is_already_checked_in(message: str) -> bool:
	lowered = (message or '').lower()
	return any(keyword in lowered for keyword in ALREADY_CHECKED_IN_KEYWORDS)


def execute_check_in(client, account_name: str, provider_config, headers: dict):
	"""执行签到请求"""
	print(f'[NETWORK] {account_name}: Executing check-in')

	checkin_headers = headers.copy()
	checkin_headers.update({'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest'})

	sign_in_url = f'{provider_config.domain}{provider_config.sign_in_path}'
	response = client.post(sign_in_url, headers=checkin_headers, timeout=30)

	print(f'[RESPONSE] {account_name}: Response status code {response.status_code}')

	if response.status_code != 200:
		print(f'[FAILED] {account_name}: Check-in failed - HTTP {response.status_code}')
		return False

	try:
		result = response.json()
	except json.JSONDecodeError:
		print(f'[FAILED] {account_name}: Check-in failed - Invalid response format')
		return False

	if result.get('success'):
		print(f'[SUCCESS] {account_name}: Check-in successful!')
		return True

	message = result.get('message') or result.get('msg') or 'Unknown error'
	if _is_already_checked_in(message):
		print(f'[SUCCESS] {account_name}: Already checked in today')
		return True

	print(f'[FAILED] {account_name}: Check-in failed - {message}')
	return False


def format_check_in_notification(detail: dict) -> str:
	"""格式化签到通知消息"""
	lines = [
		f'[CHECK-IN] {detail["name"]}',
		'  ━━━━━━━━━━━━━━━━━━━━',
		'  签到前',
		f'     余额: ${detail["before_quota"]:.2f}  |  累计消耗: ${detail["before_used"]:.2f}',
		'  签到后',
		f'     余额: ${detail["after_quota"]:.2f}  |  累计消耗: ${detail["after_used"]:.2f}',
	]

	has_reward = detail['check_in_reward'] != 0
	has_usage = detail['usage_increase'] != 0

	if has_reward or has_usage:
		lines.append('  ━━━━━━━━━━━━━━━━━━━━')

		if not has_reward and has_usage:
			lines.append('  今日已签到（期间有使用）')

		if has_reward:
			lines.append(f'  签到获得: +${detail["check_in_reward"]:.2f}')

		if has_usage:
			lines.append(f'  期间消耗: ${detail["usage_increase"]:.2f}')

		if detail['balance_change'] != 0:
			change_symbol = '+' if detail['balance_change'] > 0 else ''
			lines.append(f'  余额变化: {change_symbol}${detail["balance_change"]:.2f}')
	else:
		lines.extend(['  ━━━━━━━━━━━━━━━━━━━━', '  今日已签到，无变化'])

	return '\n'.join(lines)


async def check_in_account(account: AccountConfig, account_index: int, app_config: AppConfig):
	"""为单个账号执行签到操作"""
	account_name = account.get_display_name(account_index)
	print(f'\n[PROCESSING] Starting to process {account_name}')

	provider_config = app_config.get_provider(account.provider)
	if not provider_config:
		print(f'[FAILED] {account_name}: Provider "{account.provider}" not found in configuration')
		return False, None, None

	print(f'[INFO] {account_name}: Using provider "{account.provider}" ({provider_config.domain})')

	# 认证方式优先级：PAT > 邮箱密码 > 旧 session cookies
	all_cookies = None
	resolved_api_user: str | None = None
	access_token: str | None = None
	auth_method = None
	if account.has_access_token():
		assert account.access_token is not None
		access_token = account.access_token
		auth_method = 'personal access token'
		print(f'[AUTH] {account_name}: Using PAT {mask_secret(access_token)} (no browser needed)')
	elif account.has_login_credentials():
		print(f'[INFO] {account_name}: Attempting email/password login (priority)...')
		assert account.email is not None and account.password is not None
		login_result = await login_with_credentials(
			account_name,
			provider_config,
			account.provider,
			account.email,
			account.password,
		)
		if login_result:
			all_cookies = login_result.cookies
			resolved_api_user = login_result.api_user
			auth_method = 'email/password'
		else:
			print(f'[FAILED] {account_name}: Email/password login failed, will not use stale session cookies')
			return False, None, None
	else:
		user_cookies = parse_cookies(account.cookies)
		if not user_cookies:
			print(f'[FAILED] {account_name}: Invalid configuration format')
			return False, None, None
		waf_cookies = await ensure_waf_cookies(account_name, provider_config)
		if waf_cookies is None:
			return False, None, None
		all_cookies = {**waf_cookies, **user_cookies}
		auth_method = 'session cookies'

	if access_token:
		# PAT 路径：WAF cookie 用纯 Python 解，失败才回落浏览器
		waf_cookies = await ensure_waf_cookies(account_name, provider_config)
		if waf_cookies is None:
			return False, None, None
		all_cookies = waf_cookies
	elif not all_cookies:
		return False, None, None

	print(f'[AUTH] {account_name}: Using auth method -> {auth_method}')

	return run_check_in_requests(
		all_cookies,
		account,
		account_name,
		provider_config,
		api_user_override=resolved_api_user,
		access_token=access_token,
		use_proxy=provider_config.use_proxy,
	)


def run_check_in_requests(
	all_cookies: dict,
	account: AccountConfig,
	account_name: str,
	provider_config,
	*,
	api_user_override: str | None = None,
	access_token: str | None = None,
	use_proxy: bool = False,
) -> tuple[bool, dict | None, dict | None]:
	"""执行 HTTP 签到请求（同步，避免在 async 上下文中使用阻塞 httpx）。"""
	try:
		client_kwargs: dict = {'http2': True, 'timeout': 30.0}
		proxy_url = get_proxy_server(use_proxy=use_proxy)
		if proxy_url:
			client_kwargs['proxy'] = proxy_url
			if is_debug_enabled():
				print(f'[INFO] {account_name}: HTTP client proxy enabled: {proxy_url}')
			else:
				print(f'[INFO] {account_name}: HTTP client proxy enabled')
		elif use_proxy:
			print(f'[WARN] {account_name}: Provider requires proxy but CHECKIN_PROXY_URL is not set')

		with httpx.Client(**client_kwargs) as client:
			client.cookies.update(all_cookies)

			headers = {
				'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36',
				'Accept': 'application/json, text/plain, */*',
				'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
				'Accept-Encoding': 'gzip, deflate, br, zstd',
				'Referer': provider_config.domain,
				'Origin': provider_config.domain,
				'Connection': 'keep-alive',
				'Sec-Fetch-Dest': 'empty',
				'Sec-Fetch-Mode': 'cors',
				'Sec-Fetch-Site': 'same-origin',
			}

			if access_token:
				headers['Authorization'] = f'Bearer {access_token}'
			else:
				api_user = api_user_override or account.api_user
				if api_user:
					headers[provider_config.api_user_key] = api_user

			user_info_url = f'{provider_config.domain}{provider_config.user_info_path}'
			user_info_before = get_user_info(client, headers, user_info_url)
			if user_info_before and user_info_before.get('success'):
				print(user_info_before['display'])
			elif user_info_before:
				print(user_info_before.get('error', 'Unknown error'))

			if provider_config.needs_manual_check_in():
				success = execute_check_in(client, account_name, provider_config, headers)
				user_info_after = get_user_info(client, headers, user_info_url)
				return success, user_info_before, user_info_after

			user_info_after = get_user_info(client, headers, user_info_url)
			if user_info_after and user_info_after.get('success'):
				print(f'[INFO] {account_name}: Check-in completed automatically (triggered by user info request)')
				return True, user_info_before, user_info_after
			error = user_info_after.get('error', 'Unknown error') if user_info_after else 'Unknown error'
			print(f'[FAILED] {account_name}: Auto check-in failed - {error}')
			return False, user_info_before, user_info_after

	except Exception as e:
		print(f'[FAILED] {account_name}: Error occurred during check-in process - {str(e)[:50]}...')
		return False, None, None


def check_in_jiubanai_account(account_info, account_index):
	"""为单个 jiubanai 账号执行签到操作"""
	account_name = f'jiubanai Account {account_index + 1}'
	print(f'\n[PROCESSING] Starting to process {account_name}')

	# 解析账号配置
	cookies_data = account_info.get('cookies', {})
	veloera_user = account_info.get('veloera_user', '')

	if not veloera_user:
		print(f'[FAILED] {account_name}: veloera_user identifier not found')
		return False, 'veloera_user identifier not found'

	# 解析用户 cookies
	user_cookies = parse_cookies(cookies_data)
	if not user_cookies:
		print(f'[FAILED] {account_name}: Invalid configuration format')
		return False, 'Invalid configuration format'

	# 使用 httpx 进行 API 请求（jiubanai 无需 WAF 绕过）
	client = httpx.Client(http2=True, timeout=30.0)

	try:
		# 设置 cookies
		client.cookies.update(user_cookies)

		# 构建请求头
		headers = {
			'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36',
			'Accept': '*/*',
			'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
			'Accept-Encoding': 'gzip, deflate, br',
			'Referer': 'https://gy.jiubanai.com/app/me',
			'Host': 'gy.jiubanai.com',
			'Connection': 'keep-alive',
			'veloera-user': veloera_user,
		}

		print(f'[NETWORK] {account_name}: Executing check-in')

		response = client.post('https://gy.jiubanai.com/api/user/check_in', headers=headers, timeout=30)

		print(f'[RESPONSE] {account_name}: Response status code {response.status_code}')

		if response.status_code == 200:
			try:
				result = response.json()
				if result.get('success'):
					quota = result.get('data', {}).get('quota', 0)
					message = result.get('message', '签到成功')
					print(f'[SUCCESS] {account_name}: {message}')
					user_info_text = f'{message}\n💰 Quota gained: {quota}'
					return True, user_info_text
				else:
					error_msg = result.get('message', 'Unknown error')
					print(f'[FAILED] {account_name}: Check-in failed - {error_msg}')
					return False, error_msg
			except json.JSONDecodeError:
				error_msg = 'Invalid response format'
				print(f'[FAILED] {account_name}: {error_msg}')
				return False, error_msg
		else:
			error_msg = f'HTTP {response.status_code}'
			print(f'[FAILED] {account_name}: Check-in failed - {error_msg}')
			return False, error_msg

	except Exception as e:
		print(f'[FAILED] {account_name}: Error occurred during check-in process - {str(e)[:50]}...')
		return False, f'Error: {str(e)[:50]}'
	finally:
		client.close()


def check_in_baozi_account(account_info, account_index):
	"""为单个 baozi 账号执行签到操作"""
	account_name = account_info.get('name', f'baozi Account {account_index + 1}')
	print(f'\n[PROCESSING] Starting to process {account_name}')

	# 解析账号配置
	cookies_data = account_info.get('cookies', {})

	# 解析用户 cookies
	user_cookies = parse_cookies(cookies_data)
	if not user_cookies:
		print(f'[FAILED] {account_name}: Invalid configuration format')
		return False, 'Invalid configuration format'

	# 使用 httpx 进行 API 请求（baozi 无需 WAF 绕过）
	client = httpx.Client(http2=True, timeout=30.0)

	try:
		# 设置 cookies
		client.cookies.update(user_cookies)

		# 构建请求头
		headers = {
			'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36',
			'Accept': '*/*',
			'Host': 'lucky.5202030.xyz',
			'Connection': 'keep-alive',
		}

		print(f'[NETWORK] {account_name}: Executing check-in')

		response = client.post('https://lucky.5202030.xyz/sign', headers=headers, timeout=30)

		print(f'[RESPONSE] {account_name}: Response status code {response.status_code}')

		if response.status_code == 200:
			try:
				result = response.json()
				success = result.get('success', False)
				message = result.get('message', '未知响应')

				if success:
					print(f'[SUCCESS] {account_name}: {message}')
					quota = result.get('quota', 0)
					current_balance = result.get('current_balance', 0)
					redemption_code = result.get('redemption_code', '')
					user_info_text = f'{message}\n💰 Quota: {quota}\n💵 Current balance: {current_balance}\n🎟️ Redemption code: {redemption_code}'
					return True, user_info_text
				# 如果不是 JSON 响应，检查是否包含成功标识
				if 'success' in response.text.lower():
					print(f'[INFO] {account_name}: Response success (non-JSON), treating as success')
					return True, message
				else:
					print(f'[INFO] {account_name}: {message}')
					user_info_text = message
					return False, user_info_text
			except json.JSONDecodeError:
				error_msg = 'Invalid response format'
				print(f'[FAILED] {account_name}: {error_msg}')
				return False, error_msg
		else:
			error_msg = f'HTTP {response.status_code}'
			print(f'[FAILED] {account_name}: Check-in failed - {error_msg}')
			return False, error_msg

	except Exception as e:
		print(f'[FAILED] {account_name}: Error occurred during check-in process - {str(e)[:50]}...')
		return False, f'Error: {str(e)[:50]}'
	finally:
		client.close()


async def main():
	"""主函数"""
	if is_debug_enabled():
		print('[INFO] DEBUG_MODE enabled')
		proxy_server = os.getenv('CHECKIN_PROXY_URL', '').strip()
		if proxy_server:
			print(f'[INFO] Proxy endpoint available: {proxy_server} (enabled per provider use_proxy)')
		else:
			print('[INFO] CHECKIN_PROXY_URL not set; providers with use_proxy=true will run without proxy')
	else:
		print('[INFO] Debug mode disabled (set DEBUG_MODE=true to enable screenshots and verbose logs)')

	print('[SYSTEM] Multi-site auto check-in script started')
	print(f'[TIME] Execution time: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}')

	app_config = AppConfig.load_from_env()
	print(f'[INFO] Loaded {len(app_config.providers)} provider configuration(s)')
	if is_debug_enabled():
		for provider_name, provider in sorted(app_config.providers.items()):
			print(f'[INFO] Provider "{provider_name}": use_proxy={provider.use_proxy}')

	# 加载 AnyRouter/AgentRouter 账号配置
	accounts = load_accounts_config()
	if not accounts:
		print('[WARNING] No AnyRouter/AgentRouter accounts configured')
		accounts = []

	if accounts:
		print(f'[INFO] Found {len(accounts)} AnyRouter/AgentRouter account configuration(s)')

	last_balance_hash = load_balance_hash()

	success_count = 0
	total_count = len(accounts)
	notification_content = []
	structured_results = []  # 新增：存储结构化的签到结果
	current_balances = {}
	account_check_in_details = {}
	need_notify = False
	balance_changed = False

	# ========== 处理 AnyRouter/AgentRouter 账号 ==========
	for i, account in enumerate(accounts):
		account_key = f'account_{i + 1}'
		try:
			success, user_info_before, user_info_after = await check_in_account(account, i, app_config)
			if success:
				success_count += 1

			should_notify_this_account = False

			if not success:
				should_notify_this_account = True
				need_notify = True
				account_name = account.get_display_name(i)
				print(f'[NOTIFY] {account_name} failed, will send notification')

			if user_info_after and user_info_after.get('success'):
				current_quota = user_info_after['quota']
				current_used = user_info_after['used_quota']
				current_balances[account_key] = {'quota': current_quota, 'used': current_used}

				if user_info_before and user_info_before.get('success'):
					before_quota = user_info_before['quota']
					before_used = user_info_before['used_quota']
					after_quota = user_info_after['quota']
					after_used = user_info_after['used_quota']

					total_before = before_quota + before_used
					total_after = after_quota + after_used

					check_in_reward = total_after - total_before
					usage_increase = after_used - before_used
					balance_change = after_quota - before_quota

					account_check_in_details[account_key] = {
						'name': account.get_display_name(i),
						'before_quota': before_quota,
						'before_used': before_used,
						'after_quota': after_quota,
						'after_used': after_used,
						'check_in_reward': check_in_reward,
						'usage_increase': usage_increase,
						'balance_change': balance_change,
						'success': success,
					}

			account_result_data = {
				'account_index': i + 1,
				'account_name': account.get_display_name(i),
				'provider': account.provider,
				'success': success,
				'balance_before': user_info_before.get('display')
				if (user_info_before and user_info_before.get('success'))
				else None,
				'balance_after': user_info_after.get('display')
				if (user_info_after and user_info_after.get('success'))
				else None,
				'balance_before_raw': user_info_before.get('quota')
				if (user_info_before and user_info_before.get('success'))
				else None,
				'balance_after_raw': user_info_after.get('quota')
				if (user_info_after and user_info_after.get('success'))
				else None,
				'error_message': None if success else ((user_info_after or {}).get('error') or 'Check-in failed'),
			}
			structured_results.append(account_result_data)

			if should_notify_this_account:
				account_name = account.get_display_name(i)
				status = '[SUCCESS]' if success else '[FAIL]'
				account_result = f'{status} {account_name}'
				if user_info_after and user_info_after.get('success'):
					account_result += f'\n{user_info_after["display"]}'
				elif user_info_after:
					account_result += f'\n{user_info_after.get("error", "Unknown error")}'
				notification_content.append(account_result)

		except Exception as e:
			account_name = account.get_display_name(i)
			print(f'[FAILED] {account_name} processing exception: {e}')
			need_notify = True
			notification_content.append(f'[FAIL] {account_name} exception: {str(e)[:50]}...')

			# 添加异常的结构化数据
			structured_results.append(
				{
					'account_index': i + 1,
					'account_name': account_name,
					'provider': account.provider,
					'success': False,
					'balance_before': None,
					'balance_after': None,
					'balance_before_raw': None,
					'balance_after_raw': None,
					'error_message': f'Exception: {str(e)[:50]}...',
				}
			)

	# 检查余额变化
	current_balance_hash = generate_balance_hash(current_balances) if current_balances else None
	if current_balance_hash:
		if last_balance_hash is None:
			balance_changed = True
			need_notify = True
			print('[NOTIFY] First run detected, will send notification with current balances')
		elif current_balance_hash != last_balance_hash:
			balance_changed = True
			need_notify = True
			print('[NOTIFY] Balance changes detected, will send notification')
		else:
			print('[INFO] No balance changes detected')

	if balance_changed:
		for i, account in enumerate(accounts):
			account_key = f'account_{i + 1}'
			if account_key in account_check_in_details:
				detail = account_check_in_details[account_key]
				account_name = detail['name']
				account_result = format_check_in_notification(detail)
				if not any(account_name in item for item in notification_content):
					notification_content.append(account_result)

	if current_balance_hash:
		save_balance_hash(current_balance_hash)

	# ========== jiubanai 签到 ==========
	print('\n' + '=' * 50)
	print('[SYSTEM] Starting jiubanai check-in process')
	print('=' * 50)

	jiubanai_accounts = load_jiubanai_accounts()
	jiubanai_success = 0
	jiubanai_total = 0
	jiubanai_notification_content = []

	if jiubanai_accounts:
		print(f'[INFO] Found {len(jiubanai_accounts)} jiubanai account configurations')
		jiubanai_total = len(jiubanai_accounts)

		for i, account in enumerate(jiubanai_accounts):
			try:
				success, user_info = check_in_jiubanai_account(account, i)
				if success:
					jiubanai_success += 1

				# jiubanai 总是需要通知（无论成功失败）
				need_notify = True
				status = '[SUCCESS]' if success else '[FAIL]'
				account_result = f'{status} jiubanai Account {i + 1}'
				if user_info:
					account_result += f'\n{user_info}'
				jiubanai_notification_content.append(account_result)

				# 添加结构化数据
				structured_results.append(
					{
						'account_index': total_count + i + 1,
						'account_name': f'jiubanai Account {i + 1}',
						'provider': 'jiubanai',
						'success': success,
						'balance_before': user_info if success else None,
						'balance_after': user_info if success else None,
						'balance_before_raw': None,
						'balance_after_raw': None,
						'error_message': user_info if not success else None,
					}
				)

			except Exception as e:
				print(f'[FAILED] jiubanai Account {i + 1} processing exception: {e}')
				need_notify = True
				jiubanai_notification_content.append(f'[FAIL] jiubanai Account {i + 1} exception: {str(e)[:50]}...')

				# 添加异常的结构化数据
				structured_results.append(
					{
						'account_index': total_count + i + 1,
						'account_name': f'jiubanai Account {i + 1}',
						'provider': 'jiubanai',
						'success': False,
						'balance_before': None,
						'balance_after': None,
						'balance_before_raw': None,
						'balance_after_raw': None,
						'error_message': f'Exception: {str(e)[:50]}...',
					}
				)
	else:
		print('[INFO] No jiubanai accounts configured, skipping')

	# ========== baozi 签到 ==========
	print('\n' + '=' * 50)
	print('[SYSTEM] Starting baozi check-in process')
	print('=' * 50)

	baozi_accounts = load_baozi_accounts()
	baozi_success = 0
	baozi_total = 0
	baozi_notification_content = []

	if baozi_accounts:
		print(f'[INFO] Found {len(baozi_accounts)} baozi account configurations')
		baozi_total = len(baozi_accounts)

		for i, account in enumerate(baozi_accounts):
			try:
				success, user_info = check_in_baozi_account(account, i)
				if success:
					baozi_success += 1

				# baozi 总是需要通知（无论成功失败）
				need_notify = True
				status = '[SUCCESS]' if success else '[INFO]'
				account_name = account.get('name', f'baozi Account {i + 1}')
				account_result = f'{status} {account_name}'
				if user_info:
					account_result += f'\n{user_info}'
				baozi_notification_content.append(account_result)

				# 添加结构化数据
				structured_results.append(
					{
						'account_index': total_count + jiubanai_total + i + 1,
						'account_name': account_name,
						'provider': 'baozi',
						'success': success,
						'balance_before': user_info if success else None,
						'balance_after': user_info if success else None,
						'balance_before_raw': None,
						'balance_after_raw': None,
						'error_message': user_info if not success else None,
					}
				)

			except Exception as e:
				print(f'[FAILED] baozi Account {i + 1} processing exception: {e}')
				need_notify = True
				baozi_notification_content.append(f'[FAIL] baozi Account {i + 1} exception: {str(e)[:50]}...')

				# 添加异常的结构化数据
				account_name = account.get('name', f'baozi Account {i + 1}')
				structured_results.append(
					{
						'account_index': total_count + jiubanai_total + i + 1,
						'account_name': account_name,
						'provider': 'baozi',
						'success': False,
						'balance_before': None,
						'balance_after': None,
						'balance_before_raw': None,
						'balance_after_raw': None,
						'error_message': f'Exception: {str(e)[:50]}...',
					}
				)
	else:
		print('[INFO] No baozi accounts configured, skipping')

	# ========== 构建最终通知内容 ==========
	if need_notify and (notification_content or jiubanai_notification_content or baozi_notification_content):
		time_info = f'[TIME] Execution time: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}'

		final_notification = [time_info]

		# 添加 AnyRouter/AgentRouter 结果
		if notification_content:
			anyrouter_summary = [
				'',
				'=== AnyRouter/AgentRouter Check-in Results ===',
				'\n'.join(notification_content),
				f'[STATS] Success: {success_count}/{total_count}',
			]
			final_notification.extend(anyrouter_summary)

		# 添加 jiubanai 结果
		if jiubanai_notification_content:
			jiubanai_summary = [
				'',
				'=== jiubanai Check-in Results ===',
				'\n'.join(jiubanai_notification_content),
				f'[STATS] Success: {jiubanai_success}/{jiubanai_total}',
			]
			final_notification.extend(jiubanai_summary)

		# 添加 baozi 结果
		if baozi_notification_content:
			baozi_summary = [
				'',
				'=== baozi Check-in Results ===',
				'\n'.join(baozi_notification_content),
				f'[STATS] Success: {baozi_success}/{baozi_total}',
			]
			final_notification.extend(baozi_summary)

		# 总体统计
		total_all_success = success_count + jiubanai_success + baozi_success
		total_all_accounts = total_count + jiubanai_total + baozi_total

		if total_all_accounts > 0:
			overall_summary = []
			if total_all_success == total_all_accounts:
				overall_summary.append('\n[SUCCESS] All accounts check-in successful!')
			elif total_all_success > 0:
				overall_summary.append(f'\n[WARN] Partial success: {total_all_success}/{total_all_accounts}')
			else:
				overall_summary.append('\n[ERROR] All accounts check-in failed')
			final_notification.extend(overall_summary)

		notify_content = '\n'.join(final_notification)
		screenshot_paths = take_pending_screenshots() if is_debug_enabled() else []
		if screenshot_paths:
			github_run_id = os.getenv('GITHUB_RUN_ID', '').strip()
			github_repo = os.getenv('GITHUB_REPOSITORY', '').strip()
			screenshot_hint = f'[SCREENSHOT] {len(screenshot_paths)} debug screenshot(s) saved'
			if github_run_id and github_repo:
				run_url = f'https://github.com/{github_repo}/actions/runs/{github_run_id}'
				screenshot_hint += f'. Download artifact `checkin-screenshots-{github_run_id}` from: {run_url}'
			else:
				screenshot_hint += ' to `checkin_screenshots/`'
			notify_content += f'\n\n{screenshot_hint}'

		print('\n' + '=' * 50)
		print('[FINAL RESULTS]')
		print('=' * 50)
		print(notify_content)

		# 使用结构化通知
		notification_data = {
			'title': 'Multi-Site Check-in Alert',
			'content': notify_content,
			'summary': {
				'success_count': total_all_success,
				'total_count': total_all_accounts,
				'execution_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
			},
			'accounts': structured_results,
		}

		notify.push_message_structured(notification_data, msg_type='text')
		print('[NOTIFY] Notification sent due to failures or balance changes')
	else:
		print('[INFO] All accounts successful and no balance changes detected, notification skipped')

	# 设置退出码
	total_all_success = success_count + jiubanai_success + baozi_success
	sys.exit(0 if total_all_success > 0 else 1)


def run_main():
	"""运行主函数的包装函数"""
	try:
		asyncio.run(main())
	except KeyboardInterrupt:
		print('\n[WARNING] Program interrupted by user')
		sys.exit(1)
	except Exception as e:
		print(f'\n[FAILED] Error occurred during program execution: {e}')
		sys.exit(1)


if __name__ == '__main__':
	run_main()
