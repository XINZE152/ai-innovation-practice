/* 注册 / 登录 / 当前用户（D5-01 / CODE-REVIEW-01 批次 1 #4）
 * 依赖 api.js。令牌仅存 sessionStorage，不写 localStorage、不写日志、不进 URL。
 * 关键：me() 失败时严格区分「真 401」与「离线 / 断网 / 超时」——
 * 只有真 401 才清令牌并跳登录页；网络类错误保留登录态与当前页面。
 */
(function (global) {
  'use strict';

  var API = global.CareerAPI;

  function register(payload) {
    return API.post('/api/v1/auth/register', payload, { auth: false });
  }

  function login(payload) {
    return API.post('/api/v1/auth/login', payload, { auth: false }).then(function (res) {
      if (res.ok && res.data && res.data.access_token) {
        API.setToken(res.data.access_token);
      }
      return res;
    });
  }

  function me() {
    return API.get('/api/v1/auth/me');
  }

  function logout() {
    API.clearToken();
    global.location.assign('/login.html');
  }

  /** 页面通用：渲染登录态导航；requireLogin=true 时未登录跳登录页。 */
  function initNav(requireLogin) {
    var slot = document.getElementById('nav-user');
    var token = API.getToken();
    if (!token) {
      if (slot) {
        var a = document.createElement('a');
        a.href = '/login.html';
        a.textContent = '登录 / 注册';
        slot.appendChild(a);
      }
      if (requireLogin) { API.redirectToLogin(); }
      return;
    }
    me().then(function (res) {
      if (!slot) { return; }
      if (!res.ok) {
        // ① 真的未授权（令牌失效 / 过期）：才清令牌并跳登录页
        if (res.status === 401 || res.code === 'E_UNAUTHORIZED') {
          API.clearToken();
          if (requireLogin) { API.redirectToLogin(); }
          return;
        }
        // ② 离线 / 断网 / 超时：绝不清令牌、绝不跳登录页，只给可恢复提示
        if (API.isNetworkIssue && API.isNetworkIssue(res.code)) {
          var hint = document.createElement('span');
          hint.className = 'nav-name';
          hint.textContent = '网络暂不可用（登录态已保留）';
          slot.appendChild(hint);
          return;
        }
        // ③ 其他业务错误同样不清令牌，避免演示中途被踢出
        return;
      }
      var user = res.data.user || {};
      var name = document.createElement('span');
      name.className = 'nav-name';
      // 用户输入用 textContent，不用 innerHTML
      name.textContent = (user.display_name || '用户') + ' (' + (res.data.role || '') + ')';
      slot.appendChild(name);
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'link-btn';
      btn.textContent = '退出';
      btn.addEventListener('click', logout);
      slot.appendChild(btn);
    });
  }

  global.CareerAuth = {
    register: register,
    login: login,
    me: me,
    logout: logout,
    initNav: initNav
  };
})(window);
