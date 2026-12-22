/* 注册 / 登录 / 当前用户 / 页面级角色守卫（D5-01 / P1-1 / UI-REFACTOR-01）
 * 依赖 api.js。令牌与角色仅存 sessionStorage，不写 localStorage、不写日志、不进 URL。
 * 关键：me() 失败时严格区分「真 401」与「离线 / 断网 / 超时」——
 * 只有真 401 才清令牌并跳登录页；网络类错误保留登录态与当前页面。
 */
(function (global) {
  'use strict';

  var API = global.CareerAPI;
  var ROLE_LABELS = { student: '学生', teacher: '教师', alumnus: '校友' };

  function roleLabel(role) {
    return ROLE_LABELS[role] || role || '';
  }

  function register(payload) {
    return API.post('/api/v1/auth/register', payload, { auth: false });
  }

  function login(payload) {
    return API.post('/api/v1/auth/login', payload, { auth: false }).then(function (res) {
      if (res.ok && res.data && res.data.access_token) {
        API.setToken(res.data.access_token);
        if (API.setRole && res.data.user && res.data.user.role) {
          API.setRole(res.data.user.role);
        }
        if (API.setDisplayName && res.data.user && res.data.user.display_name) {
          API.setDisplayName(res.data.user.display_name);
        }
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

  function renderRoleDenied(role) {
    var main = document.querySelector('main.container');
    if (!main) { return; }
    main.textContent = '';
    var card = document.createElement('section');
    card.className = 'card';
    card.style.marginTop = '24px';
    var h1 = document.createElement('h1');
    h1.className = 'page-title';
    h1.textContent = '当前角色暂不可访问本页面';
    var p = document.createElement('p');
    p.className = 'muted';
    p.textContent = '你当前登录的角色为「' + roleLabel(role)
      + '」。个人技能自评、AI 简历与模拟面试仅面向学生账号开放，以保证学生个人数据与取证记录隔离。';
    var actions = document.createElement('div');
    actions.className = 'cta-row';
    var back = document.createElement('a');
    back.className = 'primary';
    back.href = '/me.html';
    back.textContent = role === 'teacher' ? '返回教师工作台' : '返回我的主页';
    var jobs = document.createElement('a');
    jobs.className = 'ghost';
    jobs.href = '/jobs.html';
    jobs.textContent = '前往企业需求池';
    actions.appendChild(back);
    actions.appendChild(jobs);
    card.appendChild(h1);
    card.appendChild(p);
    card.appendChild(actions);
    main.appendChild(card);
  }

  /** 页面通用：渲染登录态导航；requireLogin=true 时未登录跳登录页；支持 options.allowedRoles。 */
  function initNav(requireLogin, options) {
    options = options || {};
    var slot = document.getElementById('nav-user');
    var token = API.getToken();
    if (!token) {
      if (slot) {
        slot.textContent = '';
        var a = document.createElement('a');
        a.className = 'nav-guest-link';
        a.href = '/login.html';
        a.textContent = '登录 / 注册';
        slot.appendChild(a);
      }
      if (requireLogin) { API.redirectToLogin(); }
      return;
    }
    me().then(function (res) {
      if (!res.ok) {
        if (res.status === 401 || res.code === 'E_UNAUTHORIZED') {
          API.clearToken();
          if (requireLogin) { API.redirectToLogin({ expired: true }); }
          return;
        }
        if (slot && API.isNetworkIssue && API.isNetworkIssue(res.code)) {
          slot.textContent = '';
          var hint = document.createElement('span');
          hint.className = 'nav-name';
          hint.textContent = '网络暂不可用（登录态已保留）';
          slot.appendChild(hint);
        }
        return;
      }
      var user = res.data.user || {};
      var role = res.data.role || user.role || '';
      var displayName = user.display_name || '';
      if (API.setRole) { API.setRole(role); }
      if (API.setDisplayName && displayName) { API.setDisplayName(displayName); }
      if (global.CareerNav && typeof global.CareerNav.render === 'function') {
        global.CareerNav.render(role, displayName);
      }
      if (slot) {
        slot.textContent = '';
        var displayName = user.display_name || '用户';
        var avatar = document.createElement('span');
        avatar.className = 'nav-avatar';
        avatar.setAttribute('aria-hidden', 'true');
        avatar.textContent = displayName.charAt(0).toUpperCase();
        slot.appendChild(avatar);

        var name = document.createElement('span');
        name.className = 'nav-name';
        name.textContent = displayName + ' (' + roleLabel(role) + ')';
        slot.appendChild(name);

        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'nav-logout-btn';
        btn.textContent = '退出';
        btn.addEventListener('click', logout);
        slot.appendChild(btn);
      }
      if (Array.isArray(options.allowedRoles) && options.allowedRoles.indexOf(role) < 0) {
        renderRoleDenied(role);
        return;
      }
      if (typeof options.onUser === 'function') {
        options.onUser(res.data);
      }
    });
  }

  global.CareerAuth = {
    register: register,
    login: login,
    me: me,
    logout: logout,
    initNav: initNav,
    roleLabel: roleLabel
  };
})(window);
