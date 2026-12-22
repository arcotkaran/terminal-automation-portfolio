/* Feedback / bug reporter.
 *
 * A floating "Report" button (bottom-right) that lets the user:
 *   1. Click Report        -> enter select mode (crosshair, dim overlay).
 *   2. Click-drag to draw a rectangle around the problem area.
 *   3. Fill in kind (bug / improvement / question) + description.
 *   4. Submit             -> POST to /api/feedback which writes JSON to
 *                            feedback/<timestamp>_<kind>.json on disk.
 *
 * ESC cancels at any point. Runs entirely client-side except the tiny
 * Flask POST handler in web/app.py.
 */
(function () {
  'use strict';

  // --- State machine: 'idle' -> 'selecting' -> 'dragging' -> 'idle'
  let mode = 'idle';
  let startX = 0, startY = 0;
  let overlayEl = null, rectEl = null, hintEl = null;
  let modalEl = null, backdropEl = null;
  let lastRect = null;

  // --- DOM helpers --------------------------------------------------------
  function ensureOverlay() {
    if (overlayEl) return;
    overlayEl = document.createElement('div');
    overlayEl.className = 'fb-overlay';
    document.body.appendChild(overlayEl);

    rectEl = document.createElement('div');
    rectEl.className = 'fb-selection';
    overlayEl.appendChild(rectEl);

    hintEl = document.createElement('div');
    hintEl.className = 'fb-hint';
    hintEl.textContent = 'Drag to select an area · Esc to cancel';
    overlayEl.appendChild(hintEl);
  }

  function ensureLauncher() {
    if (document.getElementById('fb-launcher')) return;
    const btn = document.createElement('button');
    btn.id = 'fb-launcher';
    btn.className = 'fb-launcher';
    btn.title = 'Report a bug or improvement (or press R)';
    btn.innerHTML =
      '<span class="fb-launcher-icon">!</span>' +
      '<span class="fb-launcher-text">Report</span>';
    btn.addEventListener('click', function (e) {
      e.stopPropagation();
      if (mode === 'idle') startSelectMode();
      else cancelAll();
    });
    document.body.appendChild(btn);
  }

  // --- Mode transitions ---------------------------------------------------
  function startSelectMode() {
    mode = 'selecting';
    ensureOverlay();
    overlayEl.style.display = 'block';
    rectEl.style.display = 'none';
    hintEl.style.display = 'block';
    setLauncherState('cancel');
  }

  function endSelectMode() {
    mode = 'idle';
    if (overlayEl) overlayEl.style.display = 'none';
    setLauncherState('report');
  }

  function cancelAll() {
    if (modalEl) closeModal();
    endSelectMode();
  }

  function setLauncherState(state) {
    const btn = document.getElementById('fb-launcher');
    if (!btn) return;
    const text = btn.querySelector('.fb-launcher-text');
    const icon = btn.querySelector('.fb-launcher-icon');
    if (state === 'cancel') {
      btn.classList.add('fb-launcher-active');
      text.textContent = 'Cancel';
      icon.textContent = '×';
    } else {
      btn.classList.remove('fb-launcher-active');
      text.textContent = 'Report';
      icon.textContent = '!';
    }
  }

  // --- Mouse handlers -----------------------------------------------------
  function insideLauncher(target) {
    while (target) {
      if (target.id === 'fb-launcher') return true;
      target = target.parentElement;
    }
    return false;
  }
  function insideModal(target) {
    while (target) {
      if (target.classList && target.classList.contains('fb-modal')) return true;
      target = target.parentElement;
    }
    return false;
  }

  function onMouseDown(e) {
    if (mode !== 'selecting') return;
    if (insideLauncher(e.target) || insideModal(e.target)) return;
    e.preventDefault();
    startX = e.clientX;
    startY = e.clientY;
    rectEl.style.left = startX + 'px';
    rectEl.style.top = startY + 'px';
    rectEl.style.width = '0px';
    rectEl.style.height = '0px';
    rectEl.style.display = 'block';
    hintEl.style.display = 'none';
    mode = 'dragging';
  }

  function onMouseMove(e) {
    if (mode !== 'dragging') return;
    const x = Math.min(startX, e.clientX);
    const y = Math.min(startY, e.clientY);
    const w = Math.abs(e.clientX - startX);
    const h = Math.abs(e.clientY - startY);
    rectEl.style.left = x + 'px';
    rectEl.style.top = y + 'px';
    rectEl.style.width = w + 'px';
    rectEl.style.height = h + 'px';
  }

  function onMouseUp(e) {
    if (mode !== 'dragging') return;
    mode = 'idle';
    const r = rectEl.getBoundingClientRect();
    if (r.width < 5 || r.height < 5) {
      // Treat as a click, not a drag — just cancel.
      endSelectMode();
      return;
    }
    lastRect = {
      x: Math.round(r.left), y: Math.round(r.top),
      w: Math.round(r.width), h: Math.round(r.height),
    };
    showModal();
  }

  // --- Modal --------------------------------------------------------------
  function showModal() {
    backdropEl = document.createElement('div');
    backdropEl.className = 'fb-modal-backdrop';
    backdropEl.addEventListener('click', closeModal);
    document.body.appendChild(backdropEl);

    modalEl = document.createElement('div');
    modalEl.className = 'fb-modal';
    modalEl.innerHTML =
      '<div class="fb-modal-head">Report an issue</div>' +
      '<div class="fb-modal-body">' +
        '<div class="fb-page-context">' +
          '<div><b>Page</b> ' + escapeHtml(window.location.pathname) + '</div>' +
          '<div><b>Area</b> ' + lastRect.w + '×' + lastRect.h + ' at (' + lastRect.x + ',' + lastRect.y + ')</div>' +
        '</div>' +
        '<label class="fb-label">Kind</label>' +
        '<div class="fb-radio-row">' +
          '<label><input type="radio" name="fb-kind" value="bug" checked> Bug</label>' +
          '<label><input type="radio" name="fb-kind" value="improvement"> Improvement</label>' +
          '<label><input type="radio" name="fb-kind" value="question"> Question</label>' +
        '</div>' +
        '<label class="fb-label">Description</label>' +
        '<textarea class="fb-textarea" placeholder="What is wrong, or what would you like changed? Include steps to reproduce if relevant."></textarea>' +
        '<div class="fb-modal-foot">' +
          '<button class="fb-btn fb-btn-cancel" type="button">Cancel</button>' +
          '<button class="fb-btn fb-btn-submit" type="button">Save report</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(modalEl);

    setTimeout(function () {
      modalEl.querySelector('.fb-textarea').focus();
    }, 30);

    modalEl.querySelector('.fb-btn-cancel').addEventListener('click', closeModal);
    modalEl.querySelector('.fb-btn-submit').addEventListener('click', submitReport);
  }

  function closeModal() {
    if (modalEl) { modalEl.remove(); modalEl = null; }
    if (backdropEl) { backdropEl.remove(); backdropEl = null; }
    endSelectMode();
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return {
        '&': '&amp;', '<': '&lt;', '>': '&gt;',
        '"': '&quot;', "'": '&#39;',
      }[c];
    });
  }

  // --- Filter-state snapshot ---------------------------------------------
  function collectContext() {
    function readSelect(id) {
      const el = document.getElementById(id);
      if (!el) return null;
      const single = el.querySelector('.Select-value-label');
      if (single) return single.textContent.trim();
      const multi = Array.from(el.querySelectorAll('.Select-value-label'))
        .map(function (x) { return x.textContent.trim(); });
      return multi.length ? multi : null;
    }
    const summary = document.querySelector('#filter-summary');
    return {
      time_preset: readSelect('time-preset'),
      time_range: summary ? summary.textContent.trim() : null,
      crane_class: readSelect('crane-class-select'),
      move_types: readSelect('move-type-select'),
    };
  }

  // --- Submit ------------------------------------------------------------
  async function submitReport() {
    const desc = modalEl.querySelector('.fb-textarea').value.trim();
    if (!desc) {
      alert('Please add a description before saving.');
      return;
    }
    const kind = modalEl.querySelector('input[name="fb-kind"]:checked').value;
    const payload = {
      kind: kind,
      description: desc,
      url_path: window.location.pathname,
      url_full: window.location.href,
      viewport: { w: window.innerWidth, h: window.innerHeight },
      selection: lastRect,
      filters: collectContext(),
      user_agent: navigator.userAgent,
      client_timestamp: new Date().toISOString(),
    };
    try {
      const res = await fetch('/api/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data = await res.json();
      showToast('Saved: ' + (data.file || 'report'));
    } catch (err) {
      showToast('Failed to save: ' + err.message, true);
    }
    closeModal();
  }

  function showToast(msg, isError) {
    const t = document.createElement('div');
    t.className = 'fb-toast' + (isError ? ' fb-toast-error' : '');
    t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(function () { t.style.opacity = '0'; }, 2600);
    setTimeout(function () { t.remove(); }, 3200);
  }

  // --- Wire up globally --------------------------------------------------
  document.addEventListener('mousedown', onMouseDown, true);
  document.addEventListener('mousemove', onMouseMove, true);
  document.addEventListener('mouseup', onMouseUp, true);
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') cancelAll();
    else if ((e.key === 'r' || e.key === 'R')
              && !e.ctrlKey && !e.metaKey && !e.altKey
              && document.activeElement.tagName !== 'INPUT'
              && document.activeElement.tagName !== 'TEXTAREA'
              && mode === 'idle') {
      startSelectMode();
    }
  });

  // Dash may re-render the layout during navigation; keep the launcher
  // guaranteed-present with a tiny watchdog.
  function watchdog() {
    if (document.body) ensureLauncher();
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', watchdog);
  } else {
    watchdog();
  }
  setInterval(watchdog, 1500);
})();
