/* NAV-01 / P1-1（2026-12-21）：按角色隔离的全站统一主导航。
 * - 未登录：首页 / 去向探索 / 注册 / 登录
 * - 学生（student）：完整学习与求职主流程
 * - 教师（teacher）：首页 / 教师工作台 / 企业需求 / 技能分析 / 去向探索（隐藏学生个人自评/简历/面试）
 * - 校友（alumnus）：首页 / 我的 / 企业需求 / 技能分析 / 去向探索
 * DOM 只用 textContent 构造，不写任何存储。
 */
(function (global) {
  'use strict';
  var API = global.CareerAPI;

  var GUEST_ITEMS = [
    { href: '/', label: '首页' },
    { href: '/explore.html', label: '去向探索' },
    { href: '/register.html', label: '注册' },
    { href: '/login.html', label: '登录' }
  ];
  var STUDENT_ITEMS = [
    { href: '/', label: '首页' },
    { href: '/me.html', label: '我的' },
    { href: '/explore.html', label: '去向探索' },
    { href: '/jobs.html', label: '企业需求' },
    { href: '/skills.html', label: '技能分析' },
    { href: '/profile.html', label: '技能自评' },
    { href: '/resume.html', label: 'AI 简历' },
    { href: '/interview.html', label: '模拟面试' }
  ];
  var TEACHER_ITEMS = [
    { href: '/', label: '首页' },
    { href: '/me.html', label: '教师工作台' },
    { href: '/jobs.html', label: '企业需求' },
    { href: '/skills.html', label: '技能分析' },
    { href: '/explore.html', label: '去向探索' }
  ];
  var ALUMNUS_ITEMS = [
    { href: '/', label: '首页' },
    { href: '/me.html', label: '我的' },
    { href: '/jobs.html', label: '企业需求' },
    { href: '/skills.html', label: '技能分析' },
    { href: '/explore.html', label: '去向探索' }
  ];

  function itemsForRole(role) {
    if (role === 'teacher') { return TEACHER_ITEMS; }
    if (role === 'alumnus') { return ALUMNUS_ITEMS; }
    return STUDENT_ITEMS;
  }

  function isActive(href) {
    var path = global.location.pathname;
    return href === '/' ? (path === '/' || path === '/index.html') : path === href;
  }

  function render(roleOverride) {
    var nav = document.getElementById('site-nav');
    if (!nav) { return; }
    var token = API && typeof API.getToken === 'function' ? API.getToken() : null;
    var role = roleOverride || (API && typeof API.getRole === 'function' ? API.getRole() : '');
    var items = token ? itemsForRole(role) : GUEST_ITEMS;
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
    document.addEventListener('DOMContentLoaded', function () { render(); });
  } else {
    render();
  }
})(window);
