/* NAV-01（2026-12-21）：全站统一主导航。
 * 所有页面共用同一套导航：未登录显示 首页 / 注册 / 登录；登录成功后显示全部业务页。
 * 依赖 api.js（getToken）；与 auth.js::initNav() 配合——auth.js 负责右侧用户区，本文件负责左侧主导航。
 * DOM 只用 textContent 构造，不写任何存储。
 */
(function (global) {
  'use strict';
  var API = global.CareerAPI;

  var GUEST_ITEMS = [
    { href: '/', label: '首页' },
    { href: '/register.html', label: '注册' },
    { href: '/login.html', label: '登录' }
  ];
  var AUTH_ITEMS = [
    { href: '/', label: '首页' },
    { href: '/me.html', label: '我的' },
    { href: '/explore.html', label: '去向探索' },
    { href: '/jobs.html', label: '企业需求' },
    { href: '/skills.html', label: '技能分析' },
    { href: '/profile.html', label: '技能自评' },
    { href: '/resume.html', label: 'AI 简历' },
    { href: '/interview.html', label: '模拟面试' }
  ];

  function isActive(href) {
    var path = global.location.pathname;
    return href === '/' ? (path === '/' || path === '/index.html') : path === href;
  }

  function render() {
    var nav = document.getElementById('site-nav');
    if (!nav) { return; }
    var token = API && typeof API.getToken === 'function' ? API.getToken() : null;
    var items = token ? AUTH_ITEMS : GUEST_ITEMS;
    nav.textContent = '';
    items.forEach(function (item) {
      var a = document.createElement('a');
      a.href = item.href;
      a.textContent = item.label;
      if (isActive(item.href)) { a.className = 'active'; }
      nav.appendChild(a);
    });
  }

  global.CareerNav = { render: render };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', render);
  } else {
    render();
  }
})(window);
