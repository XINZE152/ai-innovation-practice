/* 统一 API 封装（D5-01）
 * - 所有接口走同源 /api/v1/*，无 CORS、无构建。
 * - 统一响应信封 {code, message, trace_id, data}：成功 code === "OK"。
 * - 令牌只存 sessionStorage，绝不写 localStorage / URL / 日志。
 * - 401 自动清除令牌并跳登录页。
 */
(function (global) {
  'use strict';

  var TOKEN_KEY = 'career_token';

  function getToken() {
    try { return global.sessionStorage.getItem(TOKEN_KEY) || ''; }
    catch (e) { return ''; }
  }

  function setToken(token) {
    try { global.sessionStorage.setItem(TOKEN_KEY, token || ''); }
    catch (e) { /* 隐私模式下 sessionStorage 不可用时静默忽略，不写日志 */ }
  }

  function clearToken() {
    try { global.sessionStorage.removeItem(TOKEN_KEY); }
    catch (e) { /* 同上 */ }
  }

  function redirectToLogin() {
    clearToken();
    // 令牌不进 URL；用相对路径跳转
    if (global.location && global.location.pathname !== '/login.html') {
      global.location.assign('/login.html');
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

    return global.fetch(path, init).then(function (resp) {
      return resp.text().then(function (text) {
        var payload;
        try { payload = text ? JSON.parse(text) : {}; }
        catch (e) { payload = { code: 'E_INVALID_PARAM', message: '响应格式错误', data: {} }; }
        var result = {
          ok: resp.ok && payload.code === 'OK',
          code: payload.code || '',
          message: payload.message || '',
          trace_id: payload.trace_id || '',
          data: payload.data || {},
          status: resp.status
        };
        if (resp.status === 401 && options.auth !== false) {
          redirectToLogin();
        }
        return result;
      });
    }).catch(function () {
      // 不打印网络错误里的 URL（避免令牌等信息泄露）
      return { ok: false, code: 'E_NETWORK', message: '网络异常，请稍后重试', trace_id: '', data: {}, status: 0 };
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
    getToken: getToken,
    setToken: setToken,
    clearToken: clearToken,
    redirectToLogin: redirectToLogin,
    request: request,
    get: get,
    post: post,
    put: put,
    escapeHtml: escapeHtml,
    showMessage: showMessage
  };
})(window);
