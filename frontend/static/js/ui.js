/* 极简 UI 工具（CODE-REVIEW-01 批次 2 #8 / #9）
 * 依赖：无（可单独加载）。零构建、无外部库。
 * - setLoading(btn, bool)：给按钮插入 / 移除纯 CSS 转圈元素，**保留按钮原有文案**，
 *   同时维护 disabled 状态。所有 DOM 操作只用 createElement / textContent，不解析 HTML。
 * - attachCounter(textarea, min, max)：在 textarea 右下角显示「当前字数 / 上限」，
 *   未达下限时给出行内提示；不改动 textarea 的 id / name / maxlength / 值。
 */
(function (global) {
  'use strict';

  var SPINNER_MARK = 'spinner';

  function setLoading(btn, busy) {
    if (!btn) { return; }
    var mark = btn.querySelector('.' + SPINNER_MARK);
    if (busy) {
      btn.disabled = true;
      btn.classList.add('is-loading');
      if (!mark) {
        mark = document.createElement('span');
        mark.className = SPINNER_MARK;
        mark.setAttribute('aria-hidden', 'true');
        btn.insertBefore(mark, btn.firstChild);
      }
      return;
    }
    btn.disabled = false;
    btn.classList.remove('is-loading');
    if (mark && mark.parentNode === btn) { btn.removeChild(mark); }
  }

  function attachCounter(textarea, min, max) {
    if (!textarea || textarea.getAttribute('data-counter') === 'on') { return; }
    var wrap = document.createElement('div');
    wrap.className = 'field-wrap';
    textarea.parentNode.insertBefore(wrap, textarea);
    wrap.appendChild(textarea);

    var counter = document.createElement('div');
    counter.className = 'char-counter';
    counter.setAttribute('aria-live', 'polite');
    wrap.appendChild(counter);
    textarea.setAttribute('data-counter', 'on');

    function update() {
      var count = textarea.value.length;
      counter.textContent = count + ' / ' + max
        + (min && count < min ? '（至少 ' + min + ' 字）' : '');
      if (min && count < min) {
        counter.classList.add('is-warn');
      } else {
        counter.classList.remove('is-warn');
      }
    }

    textarea.addEventListener('input', update);
    update();
  }

  var RECENT_RESUMES_KEY = 'career_recent_resumes';
  var INTERVIEW_TIPS_KEY = 'career_interview_tips';

  var STUDENT_STEPS = [
    { key: 'explore', label: '1. 去向探索', href: '/explore.html' },
    { key: 'profile', label: '2. 自评/快测', href: '/profile.html' },
    { key: 'skills', label: '3. 差距分析', href: '/skills.html' },
    { key: 'resume', label: '4. AI 简历', href: '/resume.html' },
    { key: 'interview', label: '5. 模拟面试', href: '/interview.html' },
    { key: 'me', label: '6. 工作台', href: '/me.html' }
  ];

  function renderStepper(container, activeKey) {
    if (!container) { return; }
    container.textContent = '';
    container.className = 'stepper';
    container.setAttribute('aria-label', '求职流程导航');
    var activeIdx = -1;
    STUDENT_STEPS.forEach(function (s, i) { if (s.key === activeKey) { activeIdx = i; } });
    STUDENT_STEPS.forEach(function (step, idx) {
      var a = document.createElement('a');
      a.href = step.href;
      a.className = 'step-item'
        + (step.key === activeKey ? ' active' : (activeIdx >= 0 && idx < activeIdx ? ' done' : ''));
      a.textContent = step.label;
      container.appendChild(a);
    });
  }

  function readJsonSession(key, fallback) {
    try {
      var raw = global.sessionStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (e) {
      return fallback;
    }
  }

  function writeJsonSession(key, value) {
    try { global.sessionStorage.setItem(key, JSON.stringify(value)); }
    catch (e) { /* 隐私模式忽略 */ }
  }

  function saveRecentResume(resumeId, title) {
    if (!resumeId) { return; }
    var list = readJsonSession(RECENT_RESUMES_KEY, []);
    if (!Array.isArray(list)) { list = []; }
    list = list.filter(function (x) { return x && x.id !== resumeId; });
    list.unshift({ id: String(resumeId), title: String(title || resumeId) });
    writeJsonSession(RECENT_RESUMES_KEY, list.slice(0, 12));
  }

  function getRecentResumes() {
    var list = readJsonSession(RECENT_RESUMES_KEY, []);
    return Array.isArray(list) ? list : [];
  }

  function saveInterviewTips(tips, resumeId) {
    writeJsonSession(INTERVIEW_TIPS_KEY, {
      tips: Array.isArray(tips) ? tips.slice(0, 8) : [],
      resume_id: resumeId ? String(resumeId) : '',
      saved_at: Date.now()
    });
  }

  function getInterviewTips() {
    var obj = readJsonSession(INTERVIEW_TIPS_KEY, null);
    return (obj && Array.isArray(obj.tips)) ? obj : null;
  }

  global.CareerUI = {
    setLoading: setLoading,
    attachCounter: attachCounter,
    renderStepper: renderStepper,
    saveRecentResume: saveRecentResume,
    getRecentResumes: getRecentResumes,
    saveInterviewTips: saveInterviewTips,
    getInterviewTips: getInterviewTips
  };
})(window);
