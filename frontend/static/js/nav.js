/* NAV-01 / UI-REFACTOR-01：极简纯白左侧边栏导航引擎。
 * - 按角色隔离菜单（未登录 / student / teacher / alumnus）
 * - 桌面端支持折叠/展开（折叠态存 sessionStorage，遵守安全自检不访问 localStorage）
 * - 移动端支持抽屉滑出与遮罩关闭
 * - 顶栏自动生成面包屑标题
 * - 所有 DOM 与 SVG 图标均使用 createElement / createElementNS / textContent 构造
 */
(function (global) {
  'use strict';
  var API = global.CareerAPI;
  var SVG_NS = 'http://www.w3.org/2000/svg';
  var COLLAPSE_KEY = 'career_sidebar_collapsed';

  var GUEST_ITEMS = [
    { href: '/', label: '首页', icon: 'home' },
    { href: '/explore.html', label: '去向探索', icon: 'compass' },
    { href: '/register.html', label: '注册', icon: 'user-plus' },
    { href: '/login.html', label: '登录', icon: 'log-in' }
  ];
  var STUDENT_ITEMS = [
    { href: '/', label: '首页', icon: 'home' },
    { href: '/explore.html', label: '去向探索', icon: 'compass' },
    { href: '/jobs.html', label: '企业需求', icon: 'briefcase' },
    { href: '/skills.html', label: '技能中心', icon: 'bar-chart' },
    { href: '/resume.html', label: 'AI 简历', icon: 'file-text' },
    { href: '/interview.html', label: '模拟面试', icon: 'mic' }
  ];
  var TEACHER_ITEMS = [
    { href: '/', label: '首页', icon: 'home' },
    { href: '/jobs.html', label: '企业需求', icon: 'briefcase' },
    { href: '/me.html?panel=board', label: '人岗推荐看板', icon: 'layout' },
    { href: '/me.html?panel=import', label: '批量导入学生', icon: 'user-plus' },
    { href: '/me.html?panel=usage', label: '使用记录导出', icon: 'file-text' }
  ];
  var ALUMNUS_ITEMS = [
    { href: '/', label: '首页', icon: 'home' },
    { href: '/jobs.html', label: '企业需求', icon: 'briefcase' },
    { href: '/skills.html', label: '技能中心', icon: 'bar-chart' },
    { href: '/explore.html', label: '去向探索', icon: 'compass' }
  ];

  var ICON_PATHS = {
    home: ['M3 10.5L12 3l9 7.5', 'M5 9.5V20h14V9.5', 'M9.5 20v-6h5v6'],
    user: ['M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2', 'M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z'],
    layout: ['M3 3h7v9H3z', 'M14 3h7v5h-7z', 'M14 12h7v9h-7z', 'M3 16h7v5H3z'],
    compass: ['M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z', 'M16.24 7.76l-2.12 6.36-6.36 2.12 2.12-6.36 6.36-2.12z'],
    briefcase: ['M4 7h16a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2z', 'M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2'],
    'bar-chart': ['M18 20V10', 'M12 20V4', 'M6 20v-6'],
    'check-square': ['M9 11l3 3L22 4', 'M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11'],
    'file-text': ['M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z', 'M14 2v6h6', 'M16 13H8', 'M16 17H8', 'M10 9H8'],
    mic: ['M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z', 'M19 10v2a7 7 0 0 1-14 0v-2', 'M12 19v3'],
    'user-plus': ['M16 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2', 'M8.5 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z', 'M20 8v6', 'M23 11h-6'],
    'log-in': ['M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4', 'M10 17l5-5-5-5', 'M15 12H3'],
    'panel-left-close': ['M3 5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5z', 'M9 3v18', 'M16 15l-3-3 3-3'],
    'panel-left-open': ['M3 5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5z', 'M9 3v18', 'M14 9l3 3-3 3'],
    menu: ['M3 6h18', 'M3 12h18', 'M3 18h18']
  };

  function createIcon(name, className) {
    var svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    if (className) { svg.setAttribute('class', className); }
    svg.setAttribute('width', '18');
    svg.setAttribute('height', '18');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '1.85');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    var paths = ICON_PATHS[name] || ICON_PATHS.home;
    paths.forEach(function (d) {
      var p = document.createElementNS(SVG_NS, 'path');
      p.setAttribute('d', d);
      svg.appendChild(p);
    });
    return svg;
  }

  function itemsForRole(role) {
    if (role === 'teacher') { return TEACHER_ITEMS; }
    if (role === 'alumnus') { return ALUMNUS_ITEMS; }
    return STUDENT_ITEMS;
  }

  function isActive(href) {
    var path = global.location.pathname;
    var search = global.location.search || '';
    if (href.indexOf('?') >= 0) {
      return (path + search) === href;
    }
    if (href === '/') {
      return path === '/' || path === '/index.html';
    }
    return path === href && !search;
  }

  function readCollapsed() {
    try { return global.sessionStorage.getItem(COLLAPSE_KEY) === '1'; }
    catch (e) { return false; }
  }

  function writeCollapsed(collapsed) {
    try { global.sessionStorage.setItem(COLLAPSE_KEY, collapsed ? '1' : '0'); }
    catch (e) { /* 隐私模式忽略 */ }
  }

  function setCollapsed(collapsed) {
    if (!document.body || !document.body.classList.contains('app-shell')) { return; }
    if (collapsed) {
      document.body.classList.add('sidebar-collapsed');
    } else {
      document.body.classList.remove('sidebar-collapsed');
    }
    writeCollapsed(collapsed);
  }

  function setMobileOpen(open) {
    var backdrop = document.getElementById('sidebar-backdrop');
    if (open) {
      document.body.classList.add('sidebar-mobile-open');
      if (backdrop) { backdrop.removeAttribute('hidden'); }
    } else {
      document.body.classList.remove('sidebar-mobile-open');
      if (backdrop) { backdrop.setAttribute('hidden', ''); }
    }
  }

  function renderBreadcrumb(currentLabel) {
    var box = document.getElementById('topbar-breadcrumb');
    if (!box) { return; }
    var pageTitle = currentLabel || (document.title || '').split(' - ')[0] || '工作台';
    box.textContent = '';
    var root = document.createElement('span');
    root.className = 'crumb-root';
    root.textContent = '职业发展助手';
    var sep = document.createElement('span');
    sep.className = 'crumb-sep';
    sep.textContent = '/';
    var cur = document.createElement('span');
    cur.className = 'crumb-current';
    cur.textContent = pageTitle;
    box.appendChild(root);
    box.appendChild(sep);
    box.appendChild(cur);
  }

  var shellBound = false;
  function bindShellControls() {
    if (shellBound) { return; }
    shellBound = true;

    var collapseBtn = document.getElementById('sidebar-collapse');
    if (collapseBtn) {
      collapseBtn.textContent = '';
      collapseBtn.appendChild(createIcon('panel-left-close'));
      collapseBtn.addEventListener('click', function () { setCollapsed(true); });
    }

    var expandBtn = document.getElementById('topbar-expand');
    if (expandBtn) {
      expandBtn.textContent = '';
      expandBtn.appendChild(createIcon('panel-left-open'));
      expandBtn.addEventListener('click', function () { setCollapsed(false); });
    }

    var mobileBtn = document.getElementById('mobile-menu-btn');
    if (mobileBtn) {
      mobileBtn.textContent = '';
      mobileBtn.appendChild(createIcon('menu'));
      mobileBtn.addEventListener('click', function () {
        setMobileOpen(!document.body.classList.contains('sidebar-mobile-open'));
      });
    }

    var backdrop = document.getElementById('sidebar-backdrop');
    if (backdrop) {
      backdrop.addEventListener('click', function () { setMobileOpen(false); });
    }

    if (readCollapsed()) {
      setCollapsed(true);
    }
  }

  function render(roleOverride, displayNameOverride) {
    bindShellControls();
    var nav = document.getElementById('site-nav');
    if (!nav) { return; }
    var token = API && typeof API.getToken === 'function' ? API.getToken() : null;
    var role = roleOverride || (API && typeof API.getRole === 'function' ? API.getRole() : '');
    var displayName = displayNameOverride || (API && typeof API.getDisplayName === 'function' ? API.getDisplayName() : '');
    var items = token ? itemsForRole(role) : GUEST_ITEMS;
    var activeLabel = '';

    nav.textContent = '';
    items.forEach(function (item) {
      var a = document.createElement('a');
      a.href = item.href;
      a.title = item.label;
      var active = isActive(item.href);
      if (active) {
        a.className = 'active';
        activeLabel = item.label;
      }
      a.appendChild(createIcon(item.icon, 'nav-icon'));
      var span = document.createElement('span');
      span.className = 'nav-label';
      span.textContent = item.label;
      a.appendChild(span);
      a.addEventListener('click', function () { setMobileOpen(false); });
      nav.appendChild(a);
    });

    var meActive = isActive('/me.html');
    if (meActive && !activeLabel) {
      activeLabel = role === 'teacher' ? '教师工作台' : '我的';
    }
    renderBreadcrumb(activeLabel);

    var foot = document.getElementById('sidebar-foot');
    if (foot) {
      foot.textContent = '';
      if (token) {
        var labelText = displayName || (role === 'teacher' ? '教师工作台' : '我的');
        var userLink = document.createElement('a');
        userLink.href = '/me.html';
        userLink.className = 'sidebar-user-link' + (meActive ? ' active' : '');
        userLink.title = labelText;
        var avatar = document.createElement('span');
        avatar.className = 'sidebar-user-avatar';
        avatar.setAttribute('aria-hidden', 'true');
        avatar.textContent = labelText.charAt(0).toUpperCase();
        var nameWrap = document.createElement('span');
        nameWrap.className = 'sidebar-user-name';
        nameWrap.textContent = labelText;
        userLink.appendChild(avatar);
        userLink.appendChild(nameWrap);
        userLink.addEventListener('click', function () { setMobileOpen(false); });
        foot.appendChild(userLink);
      } else {
        var guestSpan = document.createElement('span');
        guestSpan.className = 'sidebar-foot-guest';
        guestSpan.textContent = '登录后解锁全部功能';
        foot.appendChild(guestSpan);
      }
    }
  }

  global.CareerNav = {
    render: render,
    setCollapsed: setCollapsed
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { render(); });
  } else {
    render();
  }
})(window);
