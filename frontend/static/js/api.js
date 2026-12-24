/* 统一 API 封装（D5-01 / CODE-REVIEW-01 批次 1 #4）
 * - 所有接口走同源 /api/v1/*，无 CORS、无构建。
 * - 统一响应信封 {code, message, trace_id, data}：成功 code === "OK"。
 * - 令牌只存 sessionStorage，绝不写 localStorage / URL / 日志。
 * - **只有真 401 才清令牌并跳登录页**；E_OFFLINE / E_NETWORK / E_TIMEOUT 一律
 *   保留登录态、不跳转，只在页面顶部给出可恢复提示（现场断网防翻车）。
 * - 所有请求带超时上限，避免按钮永久停在「提交中…」。
 * - PRELAUNCH-01：分级超时（默认 8s；LLM / PDF / 推荐 30s；音频 60s），
 *   显式 options.timeout 仍优先，便于单个慢接口单独调整。
 */
(function (global) {
  'use strict';

  var TOKEN_KEY = 'career_token';
  var ROLE_KEY = 'career_role';
  var DISPLAY_NAME_KEY = 'career_display_name';
  var DEFAULT_TIMEOUT_MS = 8000;
  var NETWORK_ISSUE_CODES = ['E_OFFLINE', 'E_NETWORK', 'E_TIMEOUT'];
  var CLIENT_LOG_PATH = '/api/v1/logs/client';
  var CLIENT_LOG_WINDOW_MS = 60000;
  var CLIENT_LOG_MAX_PER_MIN = 10;
  var CLIENT_LOG_DEDUPE_MS = 10000;
  var _clientLogTimestamps = [];
  var _clientLogRecent = {};

  // PRELAUNCH-01：分级超时规则。只按路径匹配（去掉 query），顺序即优先级。
  // 真实 LLM 分析、Playwright PDF 渲染、批量下载较慢 → 30s；5 MiB 音频上传 → 60s。
  var TIMEOUT_RULES = [
    { re: /^\/api\/v1\/skills\/analyze$/, ms: 30000 },
    { re: /\/pdf$/, ms: 30000 },
    { re: /^\/api\/v1\/recommendations\//, ms: 30000 },
    { re: /\/audio$/, ms: 60000 }
  ];

  function resolveTimeout(path) {
    var clean = String(path || '').split('?')[0];
    for (var i = 0; i < TIMEOUT_RULES.length; i += 1) {
      if (TIMEOUT_RULES[i].re.test(clean)) { return TIMEOUT_RULES[i].ms; }
    }
    return DEFAULT_TIMEOUT_MS;
  }

  /** 是否为「网络类」问题（与真 401 严格区分，auth.js 据此决定要不要清令牌）。 */
  function isNetworkIssue(code) {
    return NETWORK_ISSUE_CODES.indexOf(code) !== -1;
  }

  /** 顶部可恢复提示条：只用 textContent，不解析任何 HTML。 */
  function showNetworkBanner(text) {
    if (typeof document === 'undefined' || !document.body) { return; }
    var el = document.getElementById('net-banner');
    if (!el) {
      el = document.createElement('div');
      el.id = 'net-banner';
      el.className = 'net-banner';
      el.setAttribute('role', 'status');
      document.body.insertBefore(el, document.body.firstChild);
    }
    el.textContent = String(text || '');
  }

  function hideNetworkBanner() {
    if (typeof document === 'undefined') { return; }
    var el = document.getElementById('net-banner');
    if (el && el.parentNode) { el.parentNode.removeChild(el); }
  }

  /** 浏览器自身的上下线事件：离线时提示「登录态保留」，恢复后自动收起。 */
  if (typeof global.addEventListener === 'function') {
    global.addEventListener('offline', function () {
      showNetworkBanner('当前已离线：页面与登录态都会保留，恢复网络后重新点击即可继续。');
    });
    global.addEventListener('online', function () {
      hideNetworkBanner();
    });
  }

  function getToken() {
    try { return global.sessionStorage.getItem(TOKEN_KEY) || ''; }
    catch (e) { return ''; }
  }

  function setToken(token) {
    try { global.sessionStorage.setItem(TOKEN_KEY, token || ''); }
    catch (e) { /* 隐私模式下 sessionStorage 不可用时静默忽略，不写日志 */ }
  }

  function getRole() {
    try { return global.sessionStorage.getItem(ROLE_KEY) || ''; }
    catch (e) { return ''; }
  }

  function setRole(role) {
    try {
      if (role) { global.sessionStorage.setItem(ROLE_KEY, String(role)); }
      else { global.sessionStorage.removeItem(ROLE_KEY); }
    } catch (e) { /* 同上 */ }
  }

  function getDisplayName() {
    try { return global.sessionStorage.getItem(DISPLAY_NAME_KEY) || ''; }
    catch (e) { return ''; }
  }

  function setDisplayName(name) {
    try {
      if (name) { global.sessionStorage.setItem(DISPLAY_NAME_KEY, String(name)); }
      else { global.sessionStorage.removeItem(DISPLAY_NAME_KEY); }
    } catch (e) { /* 同上 */ }
  }

  function clearToken() {
    try {
      global.sessionStorage.removeItem(TOKEN_KEY);
      global.sessionStorage.removeItem(ROLE_KEY);
      global.sessionStorage.removeItem(DISPLAY_NAME_KEY);
    } catch (e) { /* 同上 */ }
  }

  function redirectToLogin(opts) {
    clearToken();
    // 令牌不进 URL；仅携带站内相对回跳路径与过期标记
    if (global.location && global.location.pathname !== '/login.html') {
      var params = [];
      var curPath = global.location.pathname + (global.location.search || '');
      if (curPath && curPath !== '/register.html' && curPath !== '/login.html') {
        params.push('next=' + encodeURIComponent(curPath));
      }
      if (opts && opts.expired) {
        params.push('expired=1');
      }
      global.location.assign('/login.html' + (params.length ? '?' + params.join('&') : ''));
    }
  }

  /**
   * 统一请求。
   * @param {string} path 以 /api/v1 开头
   * @param {object} options { method, body(对象或 FormData), auth(默认 true), headers }
   * @returns {Promise<{ok:boolean, code:string, message:string, trace_id:string, data:object, status:number}>}
   */
  function request(path, options) {
    options = options || {};
    var method = (options.method || 'GET').toUpperCase();
    var headers = Object.assign({}, options.headers || {});
    var token = getToken();
    if (options.auth !== false && token) {
      headers['Authorization'] = 'Bearer ' + token;
    }
    var init = { method: method, headers: headers, credentials: 'same-origin' };

    if (options.body !== undefined && options.body !== null && method !== 'GET' && method !== 'HEAD') {
      if (typeof FormData !== 'undefined' && options.body instanceof FormData) {
        init.body = options.body; // 浏览器自动设置 multipart boundary
      } else {
        headers['Content-Type'] = 'application/json; charset=utf-8';
        init.body = JSON.stringify(options.body);
      }
    }

    // 现场演示防翻车：浏览器明确离线时直接给出可判定结果，不发悬挂请求
    if (global.navigator && global.navigator.onLine === false) {
      var offlineMessage = '当前处于离线状态：登录态已保留，恢复网络后重试即可。';
      showNetworkBanner(offlineMessage);
      return Promise.resolve({
        ok: false, code: 'E_OFFLINE', message: offlineMessage,
        trace_id: '', data: {}, status: 0
      });
    }

    // 每个请求都有超时上限：AbortController 触发后 fetch 一定会 settle，
    // 页面里 btn.disabled=true 的「提交中…」状态不会永远卡住。
    var controller = typeof AbortController !== 'undefined'
      ? new AbortController() : null;
    var timeoutMs = Number(options.timeout) > 0
      ? Number(options.timeout) : resolveTimeout(path);
    var timer = null;
    if (controller) {
      init.signal = controller.signal;
      timer = global.setTimeout(function () { controller.abort(); }, timeoutMs);
    }
    function cleanupTimer() {
      if (timer !== null) { global.clearTimeout(timer); timer = null; }
    }

    return global.fetch(path, init).then(function (resp) {
      return resp.text().then(function (text) {
        var payload;
        try { payload = text ? JSON.parse(text) : {}; }
        catch (e) { payload = { code: 'E_INVALID_PARAM', message: '响应格式错误', data: {} }; }
        var result = {
          ok: resp.ok && payload.code === 'OK',
          code: payload.code || '',
          message: payload.message || '',
          trace_id: payload.trace_id || resp.headers.get('X-Trace-Id') || '',
          data: payload.data || {},
          status: resp.status
        };
        cleanupTimer();
        if (result.ok) { hideNetworkBanner(); }
        if (resp.status >= 500 && String(path || '').indexOf(CLIENT_LOG_PATH) !== 0) {
          reportClientError({
            level: 'error',
            event: 'api_error',
            message: 'HTTP ' + resp.status + ' ' + (result.code || 'E_INTERNAL_ERROR'),
            source: String(path || '').split('?')[0],
            client_trace_id: result.trace_id
          });
        }
        // 只有服务端真的返回 401 才清令牌并跳转；网络类错误不会走到这里
        if (resp.status === 401 && options.auth !== false) {
          redirectToLogin({ expired: true });
        }
        return result;
      });
    }).catch(function () {
      cleanupTimer();
      // 不打印网络错误里的 URL（避免令牌等信息泄露）
      var timedOut = !!(controller && controller.signal.aborted);
      var code = timedOut ? 'E_TIMEOUT' : 'E_NETWORK';
      var message = timedOut
        ? '请求超时：请确认后端服务仍在运行，然后重试（登录态已保留）。'
        : '网络异常：请检查连接后重试（登录态已保留）。';
      showNetworkBanner(message);
      if (String(path || '').indexOf(CLIENT_LOG_PATH) !== 0) {
        reportClientError({
          level: 'warn',
          event: timedOut ? 'api_timeout' : 'api_network_error',
          message: code,
          source: String(path || '').split('?')[0]
        });
      }
      return { ok: false, code: code, message: message, trace_id: '', data: {}, status: 0 };
    });
  }

  /**
   * 静默上报前端异常到 POST /api/v1/logs/client（LOGGING-01）。
   * - 防死循环：忽略上报接口自身错误；
   * - 前端节流：每分钟最多 10 条，相同 event+message 10 秒内去重；
   * - 不携带表单内容/密码，仅上报当前 pathname（剥离 query）。
   */
  function reportClientError(info) {
    try {
      if (!info || typeof global.fetch !== 'function') { return; }
      if (global.navigator && global.navigator.onLine === false) { return; }
      var source = String(info.source || '').split('?')[0].slice(0, 200);
      if (source.indexOf(CLIENT_LOG_PATH) === 0) { return; }

      var event = String(info.event || 'js_error').trim().slice(0, 64) || 'js_error';
      var message = String(info.message || 'unknown_error').trim().slice(0, 500) || 'unknown_error';
      var now = Date.now();

      var dedupeKey = event + '|' + message;
      if (_clientLogRecent[dedupeKey] && (now - _clientLogRecent[dedupeKey]) < CLIENT_LOG_DEDUPE_MS) {
        return;
      }
      _clientLogRecent[dedupeKey] = now;

      _clientLogTimestamps = _clientLogTimestamps.filter(function (ts) {
        return (now - ts) < CLIENT_LOG_WINDOW_MS;
      });
      if (_clientLogTimestamps.length >= CLIENT_LOG_MAX_PER_MIN) { return; }
      _clientLogTimestamps.push(now);

      var page = (global.location && global.location.pathname) ? String(global.location.pathname) : '/';
      var body = {
        level: (info.level === 'warn' || info.level === 'info') ? info.level : 'error',
        event: event,
        message: message,
        page: page.slice(0, 200)
      };
      if (source) { body.source = source; }
      if (typeof info.line === 'number' && isFinite(info.line)) { body.line = Math.floor(info.line); }
      if (typeof info.col === 'number' && isFinite(info.col)) { body.col = Math.floor(info.col); }
      if (info.stack) { body.stack = String(info.stack).slice(0, 2000); }
      if (info.client_trace_id) { body.client_trace_id = String(info.client_trace_id).slice(0, 64); }

      if (global.console && typeof global.console.error === 'function' && body.level === 'error') {
        global.console.error('[CareerAPI]', body.event, body.message, body.client_trace_id || '');
      }

      var headers = { 'Content-Type': 'application/json; charset=utf-8' };
      var token = getToken();
      if (token) { headers['Authorization'] = 'Bearer ' + token; }
      global.fetch(CLIENT_LOG_PATH, {
        method: 'POST',
        headers: headers,
        credentials: 'same-origin',
        keepalive: true,
        body: JSON.stringify(body)
      }).catch(function () { /* 上报失败静默忽略，绝不打断业务流程 */ });
    } catch (e) { /* 静默兜底 */ }
  }

  if (typeof global.addEventListener === 'function') {
    global.addEventListener('error', function (ev) {
      if (!ev) { return; }
      var errObj = ev.error;
      reportClientError({
        level: 'error',
        event: 'js_error',
        message: ev.message || (errObj && errObj.message) || 'Script error',
        source: ev.filename || '',
        line: typeof ev.lineno === 'number' ? ev.lineno : undefined,
        col: typeof ev.colno === 'number' ? ev.colno : undefined,
        stack: errObj && errObj.stack ? String(errObj.stack) : ''
      });
    });
    global.addEventListener('unhandledrejection', function (ev) {
      if (!ev) { return; }
      var reason = ev.reason;
      var msg = typeof reason === 'string'
        ? reason
        : ((reason && reason.message) ? String(reason.message) : 'Unhandled Promise Rejection');
      var stack = (reason && reason.stack) ? String(reason.stack) : '';
      reportClientError({
        level: 'error',
        event: 'unhandled_rejection',
        message: msg,
        stack: stack
      });
    });
  }

  function get(path, options) {
    return request(path, Object.assign({ method: 'GET' }, options || {}));
  }
  function post(path, body, options) {
    return request(path, Object.assign({ method: 'POST', body: body }, options || {}));
  }
  function put(path, body, options) {
    return request(path, Object.assign({ method: 'PUT', body: body }, options || {}));
  }

  /** 用户输入一律用 textContent；需要拼 HTML 时用本函数转义（不用 innerHTML 拼接用户数据）。 */
  function escapeHtml(value) {
    return String(value === undefined || value === null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  /** 在指定元素显示消息（textContent，不解析 HTML）。 */
  function showMessage(el, text, isError) {
    if (!el) { return; }
    el.textContent = String(text || '');
    el.className = 'msg ' + (isError ? 'msg-error' : 'msg-ok');
  }

  global.CareerAPI = {
    TOKEN_KEY: TOKEN_KEY,
    ROLE_KEY: ROLE_KEY,
    DISPLAY_NAME_KEY: DISPLAY_NAME_KEY,
    getToken: getToken,
    setToken: setToken,
    getRole: getRole,
    setRole: setRole,
    getDisplayName: getDisplayName,
    setDisplayName: setDisplayName,
    clearToken: clearToken,
    redirectToLogin: redirectToLogin,
    isNetworkIssue: isNetworkIssue,
    showNetworkBanner: showNetworkBanner,
    hideNetworkBanner: hideNetworkBanner,
    request: request,
    get: get,
    post: post,
    put: put,
    escapeHtml: escapeHtml,
    showMessage: showMessage,
    resolveTimeout: resolveTimeout,
    reportClientError: reportClientError
  };
})(window);
