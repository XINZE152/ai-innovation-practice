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

  global.CareerUI = {
    setLoading: setLoading,
    attachCounter: attachCounter
  };
})(window);
