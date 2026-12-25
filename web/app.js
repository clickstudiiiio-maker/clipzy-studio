(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const STYLES = [
    ['karaoke', 'Karaoke', '🎤'], ['hype', 'Hype', '⚡'], ['thunder', 'Thunder', '🌩'],
    ['candy', 'Candy', '🍬'], ['minimal', 'Minimal', '◻'], ['neon', 'Neon', '💜'],
    ['cinematic', 'Cinema', '🎬'], ['lesson', 'Lesson', '📚'], ['punch', 'Punch', '💥'],
    ['darkcard', 'Darkcard', '🖤'], ['typewriter', 'Type', '⌨'], ['bounce', 'Bounce', '🟡'],
    ['hormozi', 'Hormozi', '🔥'], ['mrbeast', 'MrBeast', '⚡'],
  ];
  const SAMPLE_WORDS = 'Yeh asli video clip hai animated captions ke saath'.split(' ').map((t, i) => ({ text: t, start: i * 0.55, end: (i + 1) * 0.55 }));

  const state = {
    pid: null, project: null, moments: [], selected: 0, ratio: '9-16',
    style: 'karaoke', musicId: '', tracks: [], words: [], viral: null, previewMode: 'source',
    pollTimer: null, renderTimer: null, audio: new Audio(), playingMusic: '',
    bookmarks: [], checked: new Set(), clips: [], platform: 'tiktok', recorder: null,
  };

  // ---------- theme ----------
  const savedTheme = localStorage.getItem('clipzy-theme');
  if (savedTheme) document.documentElement.dataset.theme = savedTheme;
  $('themeToggle').onclick = () => {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    localStorage.setItem('clipzy-theme', next);
  };

  // ---------- tabs & upload ----------
  document.querySelectorAll('.tab').forEach(t => t.onclick = () => {
    document.querySelectorAll('.tab').forEach(x => x.classList.remove('active'));
    t.classList.add('active');
    $('tab-url').classList.toggle('hidden', t.dataset.tab !== 'url');
    $('tab-upload').classList.toggle('hidden', t.dataset.tab !== 'upload');
  });
  document.querySelectorAll('[data-sample]').forEach(b => b.onclick = () => {
    $('urlInput').value = b.dataset.sample;
    $('startUrl').click();
  });
  $('startUrl').onclick = () => {
    const url = $('urlInput').value.trim();
    if (!/^https?:\/\//i.test(url)) { showProgress(); return toast($('progError'), 'Pehle valid https://... link daalo'); }
    startUrl(url);
  };
  $('urlInput').addEventListener('keydown', e => { if (e.key === 'Enter') $('startUrl').click(); });

  const dz = $('dropzone'), fi = $('fileInput');
  dz.addEventListener('dragover', e => { e.preventDefault(); dz.classList.add('drag'); });
  dz.addEventListener('dragleave', () => dz.classList.remove('drag'));
  dz.addEventListener('drop', e => { e.preventDefault(); dz.classList.remove('drag'); if (e.dataTransfer.files[0]) uploadFile(e.dataTransfer.files[0]); });
  fi.addEventListener('change', () => { if (fi.files[0]) uploadFile(fi.files[0]); });

  // ---------- optional YouTube cookies ----------
  const cookieStatus = () => fetch('/api/cookies').then(r => r.json()).then(d =>
    $('cookiesStatus').textContent = d.loaded ? '✅ cookies.txt loaded' : 'No cookies loaded');
  cookieStatus();
  $('cookiesFile').addEventListener('change', async e => {
    const f = e.target.files[0];
    if (!f) return;
    const text = await f.text();
    const r = await fetch('/api/cookies', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }) });
    const d = await r.json();
    $('cookiesStatus').textContent = r.ok ? '✅ ' + f.name + ' loaded' : (d.error || 'Upload failed');
  });
  $('clearCookies').onclick = async () => {
    await fetch('/api/cookies', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"clear":true}' });
    cookieStatus();
  };

  function showProgress() {
    $('progressCard').classList.remove('hidden');
    $('progError').classList.add('hidden');
    setProgress(0, 'Shuru ho raha hai...');
  }
  function setProgress(pct, stage) {
    $('progBar').style.width = Math.min(100, pct) + '%';
    $('progPct').textContent = Math.round(pct) + '%';
    $('progStage').textContent = stage;
    $('stepDownload').className = 'step' + (pct > 65 ? ' done' : pct > 2 ? ' active' : '');
    $('stepAnalyze').className = 'step' + (pct >= 100 ? ' done' : pct >= 75 ? ' active' : '');
    $('stepReady').className = 'step' + (pct >= 100 ? ' done' : '');
  }
  function toast(el, msg) {
    el.textContent = msg;
    el.classList.remove('hidden');
  }

  async function startUrl(url) {
    showProgress();
    try {
      const r = await fetch('/api/projects', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url }) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || 'Start failed');
      state.pid = d.id;
      pollProject();
    } catch (e) { toast($('progError'), e.message); }
  }

  async function uploadFile(file) {
    showProgress();
    setProgress(5, 'Uploading ' + file.name + '...');
    try {
      const r = await fetch('/api/upload', { method: 'POST', headers: { 'X-Filename': encodeURIComponent(file.name), 'Content-Type': 'application/octet-stream' }, body: file });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || 'Upload failed');
      state.pid = d.id;
      pollProject();
    } catch (e) { toast($('progError'), e.message); }
  }

  function pollProject() {
    clearInterval(state.pollTimer);
    let ticks = 0;
    const tick = async () => {
      try {
        const r = await fetch('/api/projects/' + state.pid, { cache: 'no-store' });
        const p = await r.json();
        if (p.status === 'error') {
          clearInterval(state.pollTimer);
          toast($('progError'), p.error || 'Processing failed');
          setProgress(0, 'Error');
          return;
        }
        setProgress(p.progress || 0, p.stage || 'Processing...');
        if (p.status === 'ready') {
          clearInterval(state.pollTimer);
          openProject(p);
          return;
        }
        ticks++;
        if (ticks === 8 || ticks === 20) { // back off: fast start, then slower
          clearInterval(state.pollTimer);
          state.pollTimer = setInterval(tick, ticks >= 20 ? 2500 : 1500);
        }
      } catch (e) { /* retry */ }
    };
    state.pollTimer = setInterval(tick, 1000);
    tick();
  }

  // ---------- workspace ----------
  async function openProject(p) {
    state.project = p;
    state.moments = p.moments || [];
    state.words = p.words || [];
    state.selected = 0;
    state.checked = new Set();
    state.clips = [];
    $('downloadSource').href = `/api/media/${state.pid}?download=1`;
    $('hero').classList.add('hidden');
    $('marketing').classList.add('hidden');
    $('workspace').classList.remove('hidden');
    $('projId').textContent = p.id;
    $('projTitle').textContent = p.title || 'Video';
    const m = p.meta || {};
    $('projMeta').textContent = `${fmt(m.duration)} · ${m.width || '?'}×${m.height || '?'} · ${m.has_audio ? 'audio yes' : 'no audio'} · ${(m.size / 1048576).toFixed(1)} MB`;
    const srcUrl = '/api/media/' + p.id;
    if ($('sourceVideo').dataset.src !== srcUrl) {
      $('sourceVideo').dataset.src = srcUrl;
      $('sourceVideo').src = srcUrl;
      $('sourceVideo').preload = 'metadata';
      $('sourceVideo').load();
    }
    $('resultCard').classList.add('hidden');
    $('viralPanel').classList.add('hidden');
    $('renderStatus').classList.add('hidden');
    $('trStatus').textContent = state.words.length ? `✅ ${state.words.length} auto-synced words (Whisper)` : 'No captions — Auto-transcribe dabao ya SRT/VTT daalo';
    renderMoments();
    fetch('/api/bookmarks/' + state.pid).then(r => r.json())
      .then(d => { state.bookmarks = d.ids || []; renderMoments(); }).catch(() => {});
    if (state.moments.length) selectMoment(0, false);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  function fmt(t) {
    t = Number(t) || 0;
    const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = Math.floor(t % 60);
    return (h ? h + ':' : '') + String(m).padStart(h ? 2 : 1, '0') + ':' + String(s).padStart(2, '0');
  }

  function renderMoments() {
    const el = $('momentsList');
    el.innerHTML = '';
    const filter = $('momentFilter').value;
    const visible = state.moments.map((mo, i) => ({ mo, i })).filter(({ mo }) =>
      filter === 'bookmarked' ? state.bookmarks.includes(mo.id) :
      filter === 'top' ? mo.score >= 85 : true);
    $('momentCount').textContent = `(${state.moments.length} found · ${state.bookmarks.length} bookmarked)`;
    if (!visible.length) {
      el.innerHTML = '<div class="muted" style="padding:12px;font-size:13px">Is filter mein koi moment nahi.</div>';
      return;
    }
    visible.forEach(({ mo, i }) => {
      const d = document.createElement('div');
      d.className = 'moment' + (i === state.selected ? ' sel' : '');
      d.innerHTML = `<div class="moment-play">▶</div>
        <img src="/api/thumb/${state.pid}/${mo.thumb}" alt="Moment ${mo.index}" loading="lazy" />
        <div class="moment-body">
          <div class="moment-top"><span class="tag">${mo.tag}</span><span class="score">${mo.score}</span></div>
          <div class="moment-time">${fmt(mo.start)} – ${fmt(mo.end)} · ${(mo.end - mo.start).toFixed(0)}s</div>
        </div>
        <div class="moment-actions">
          <button class="bm-btn ${state.bookmarks.includes(mo.id) ? 'on' : ''}" title="Bookmark">${state.bookmarks.includes(mo.id) ? '★' : '☆'}</button>
          <label title="Render selected"><input type="checkbox" class="sel-clip" ${state.checked.has(i) ? 'checked' : ''} /></label>
        </div>`;
      d.onclick = e => {
        if (e.target.closest('.moment-actions')) return;
        selectMoment(i, true);
      };
      d.querySelector('.bm-btn').onclick = async e => {
        e.stopPropagation();
        state.bookmarks = state.bookmarks.includes(mo.id)
          ? state.bookmarks.filter(x => x !== mo.id) : [...state.bookmarks, mo.id];
        await fetch('/api/bookmarks/' + state.pid, { method: 'POST',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids: state.bookmarks }) });
        renderMoments();
      };
      d.querySelector('.sel-clip').onchange = e => {
        if (e.target.checked) state.checked.add(i); else state.checked.delete(i);
        $('momentStatus').textContent = `${state.checked.size} selected for batch render`;
      };
      el.appendChild(d);
    });
  }
  $('momentFilter').onchange = renderMoments;

  // More clip ideas / section target / batch render
  $('moreIdeasBtn').onclick = async () => {
    if (!state.pid) return;
    $('momentStatus').textContent = '✨ Naye clip ideas dhoondh rahe hain...';
    const max = Math.min(16, state.moments.length + 4);
    await reanalyze(parseFloat($('clipLen').value), max);
    $('momentStatus').textContent = `✅ ${state.moments.length} clip ideas ready`;
  };
  $('sectionScan').onclick = async () => {
    if (!state.pid) return;
    const from = parseFloat($('sectionFrom').value) || 0;
    const to = parseFloat($('sectionTo').value) || 0;
    if (to > 0 && to <= from) return toast($('momentStatus'), 'To > From hona chahiye');
    $('momentStatus').textContent = '🔍 Section scan ho raha hai...';
    const r = await fetch('/api/analyze/' + state.pid, { method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ clip_len: parseFloat($('clipLen').value), max_clips: 8, section_from: from, section_to: to }) });
    const d = await r.json();
    if (!r.ok) return toast($('momentStatus'), d.error || 'Scan failed');
    $('workspace').classList.add('hidden'); $('hero').classList.remove('hidden'); showProgress();
    setProgress(78, 'Scanning selected section...'); pollProject();
  };
  $('renderSelectedBtn').onclick = async () => {
    const ids = Array.from(state.checked);
    if (!ids.length) return toast($('momentStatus'), 'Pehle clips ke checkboxes select karo');
    $('renderSelectedBtn').disabled = true;
    const list = ids.map(i => state.moments[i]).filter(Boolean);
    for (let k = 0; k < list.length; k++) {
      const mo = list[k];
      $('momentStatus').textContent = `🎬 Batch render ${k + 1}/${list.length}...`;
      await fetch('/api/render/' + state.pid, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(baseSettings(mo.start, mo.end)) }).then(r => r.json());
      await new Promise(res => setTimeout(res, 250));
    }
    $('renderSelectedBtn').disabled = false;
    $('momentStatus').textContent = `✅ ${list.length} clips queue ho gaye (neeche status dekho)`;
    $('renderStatus').classList.remove('hidden');
  };

  function selectMoment(i, seek) {
    state.selected = i;
    const mo = state.moments[i];
    if (!mo) return;
    document.querySelectorAll('.moment').forEach((n, k) => n.classList.toggle('sel', k === i));
    $('selectedBadge').textContent = 'Moment ' + mo.index + ' · ' + mo.tag + ' ' + mo.score;
    $('startInput').value = mo.start;
    $('endInput').value = mo.end;
    $('focusRange').value = mo.focus ?? 0.5;
    $('focusVal').textContent = Math.round((mo.focus ?? 0.5) * 100) + '%';
    $('trimLabel').textContent = `(${fmt(mo.start)} – ${fmt(mo.end)})`;
    if (seek) {
      $('sourceVideo').currentTime = mo.start + 0.1;
      $('sourceVideo').play().catch(() => {});
    }
    drawFrame();
    loadViral();
  }

  // ---------- viral caption pack ----------
  async function loadViral() {
    if (!state.pid) return;
    try {
      const body = JSON.stringify({
        start: parseFloat($('startInput').value) || 0,
        end: parseFloat($('endInput').value) || 20,
        title: state.project?.title || '',
      });
      const r = await fetch('/api/viral/' + state.pid, { method: 'POST',
        headers: { 'Content-Type': 'application/json' }, body });
      if (r.ok) {
        const v = await r.json();
        const comp = state.competitors?.suggestions;
        if (comp?.hashtags?.length) {
          v.hashtags = Array.from(new Set([...(v.hashtags || []), ...comp.hashtags])).slice(0, 14);
          v.caption = `${v.hook}\n\n${v.description}\n\n${v.hashtags.join(' ')}`;
        }
        showViral(v);
      }
    } catch (_) {}
  }
  function showViral(v) {
    if (!v) return;
    state.viral = v;
    if (v.hook && !$('hookInput').value.trim()) $('hookInput').placeholder = v.hook;
    $('vpHook').textContent = v.hook || '';
    $('vpTitle').textContent = v.title || '';
    $('vpDesc').textContent = v.description || '';
    $('vpTags').innerHTML = (v.hashtags || []).map(t => `<span>${t.replace(/[<>&"]/g, '')}</span>`).join('');
    $('vpAngles').innerHTML = (v.angles || []).map(a => `<div class="vp-angle"><strong>${esc(a.angle)}</strong>${esc(a.hook)}<br><span class="muted">${esc(a.why)}</span><br><button class="btn btn-ghost btn-sm" data-angle="${esc(a.hook)}">Use this hook</button></div>`).join('');
    $('vpAngles').querySelectorAll('[data-angle]').forEach(b => b.onclick = () => {
      $('hookInput').value = b.dataset.angle;
      toast($('vpTip'), '✅ Hook editor me apply ho gaya');
    });
    $('vpTip').textContent = (v.tip || '') + ' · ' + (v.disclaimer || '');
    $('viralPanel').classList.remove('hidden');
  }
  $('regenViral').onclick = loadViral;
  $('copyCaption').onclick = () => {
    const txt = state.viral?.caption || '';
    navigator.clipboard.writeText(txt).then(() => flash($('copyCaption'), '✅ Copied!'));
  };
  $('copyTags').onclick = () => {
    const txt = (state.viral?.hashtags || []).join(' ');
    navigator.clipboard.writeText(txt).then(() => flash($('copyTags'), '✅ Copied!'));
  };
  function flash(btn, msg) {
    const old = btn.textContent;
    btn.textContent = msg;
    setTimeout(() => btn.textContent = old, 1600);
  }

  // ---------- official social auto-post ----------
  let publishStatus = { enabled: false, connected: {} };
  async function loadPublish() {
    try {
      publishStatus = await (await fetch('/api/publish/status')).json();
      const box = $('publishTargets');
      if (!publishStatus.enabled) {
        box.innerHTML = '<span class="muted">🔒 Public demo par auto-post band hai · <a href="/publish-setup" target="_blank">Setup guide</a></span>';
        $('publishStatus').textContent = 'Own API required';
        return;
      }
      const active = Object.entries(publishStatus.connected || {}).filter(([, v]) => v).map(([k]) => k);
      $('publishStatus').textContent = active.length ? active.join(', ') + ' connected' : 'Connect account';
      box.innerHTML = active.length
        ? active.map(p => `<button class="btn btn-ghost btn-sm" data-publish="${p}">📤 Post to ${p[0].toUpperCase() + p.slice(1)}</button>`).join('') +
          '<a class="muted" href="/publish-setup" target="_blank">Manage tokens</a>'
        : '<span class="muted">Koi account connected nahi · <a href="/publish-setup" target="_blank">Connect karo</a></span>';
      box.querySelectorAll('[data-publish]').forEach(b => b.onclick = () => doPublish(b.dataset.publish, b));
    } catch (_) {}
  }
  async function doPublish(platform, btn) {
    if (!state.pid || !state.lastClip) return toast($('publishStatus'), 'Pehle clip render karo');
    const key = sessionStorage.getItem('clipzy-owner-key') || prompt('Owner key (CLIPZY_OWNER_KEY):');
    if (!key) return;
    sessionStorage.setItem('clipzy-owner-key', key);
    btn.disabled = true;
    $('publishStatus').textContent = `Posting to ${platform}...`;
    try {
      const r = await fetch('/api/publish/' + platform, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ owner_key: key, pid: state.pid, filename: state.lastClip, viral: state.viral }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || 'Publish failed');
      $('publishStatus').textContent = `✅ Posted to ${platform}`;
      toast($('publishStatus'), `✅ Posted to ${platform}`);
    } catch (e) { toast($('publishStatus'), e.message); }
    finally { btn.disabled = false; }
  }
  loadPublish();

  // ---------- platform presets, one-tap styles, canvas ----------
  $('platformOptions').querySelectorAll('button').forEach(b => b.onclick = () => {
    state.platform = b.dataset.val;
    $('platformOptions').querySelectorAll('button').forEach(x => x.classList.toggle('active', x === b));
    toast($('momentStatus'), `✅ ${b.textContent} safe-zone lagu ho gaya`);
  });
  const setStyle = id => {
    state.style = id;
    $('styleGrid').querySelectorAll('.style-btn').forEach(x => x.classList.toggle('active', x.dataset.style === id));
    updateCaptionPreview();
  };
  document.querySelectorAll('[data-preset]').forEach(b => b.onclick = () => {
    const p = b.dataset.preset;
    if (p === 'hormozi') { setStyle('hormozi'); $('hlColor').value = '#16d700'; $('posRange').value = 0.72; }
    else if (p === 'mrbeast') { setStyle('mrbeast'); $('hlColor').value = '#14d6ff'; $('posRange').value = 0.72; }
    else if (p === 'clean') { setStyle('minimal'); $('hlColor').value = '#ffffff'; $('posRange').value = 0.78; }
    else if (p === 'hook') { setStyle('punch'); $('hookInput').value = state.viral?.hook || 'Wait for it 👀'; }
    updateCaptionPreview();
    toast($('momentStatus'), '✅ Preset apply ho gaya');
  });
  $('bgSelect').onchange = () => $('bgExtra').classList.toggle('hidden', !['solid', 'image'].includes($('bgSelect').value));
  $('bgImageFile').addEventListener('change', async e => {
    const f = e.target.files[0];
    if (!f || !state.pid || !f.name.startsWith('bg_image')) {
      return toast($('extraStatus'), 'File ka naam bg_image.png ya bg_image.jpg rakho');
    }
    const r = await fetch('/api/extra/' + state.pid, { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Filename': f.name }, body: f });
    const d = await r.json();
    $('bgSelect').value = 'image';
    $('bgExtra').classList.remove('hidden');
    $('extraStatus').textContent = r.ok ? '✅ Canvas image: ' + f.name : (d.error || 'Upload failed');
  });

  // ---------- reaction split-screen, voiceover & mic recording ----------
  async function uploadExtra(f) {
    if (!f || !state.pid) return;
    const r = await fetch('/api/extra/' + state.pid, { method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream', 'X-Filename': f.name }, body: f });
    const d = await r.json();
    $('extraStatus').textContent = r.ok ? '✅ ' + d.file : (d.error || 'Upload failed');
  }
  $('reactionFile').addEventListener('change', async e => {
    const f = e.target.files[0];
    if (!f) return;
    await uploadExtra(new File([f], 'reaction.mp4', { type: f.type }));
    $('ratioOptions').querySelector('[data-val="9-16"]').click();
  });
  $('voiceFile').addEventListener('change', async e => {
    const f = e.target.files[0];
    if (f) await uploadExtra(new File([f], 'voiceover' + (f.name.match(/\.[a-z0-9]+$/i)?.[0] || '.wav'), { type: f.type }));
  });
  $('recordVoiceBtn').onclick = async () => {
    if (!state.pid) return toast($('extraStatus'), 'Pehle video project kholo');
    if (state.recorder && state.recorder.state === 'recording') {
      state.recorder.stop();
      $('recordVoiceBtn').textContent = '🔴 Record voiceover';
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const chunks = [];
      const mr = new MediaRecorder(stream);
      mr.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
      mr.onstop = async () => {
        stream.getTracks().forEach(t => t.stop());
        const blob = new Blob(chunks, { type: 'audio/webm' });
        await uploadExtra(new File([blob], 'voiceover.webm', { type: 'audio/webm' }));
      };
      state.recorder = mr;
      mr.start();
      $('recordVoiceBtn').textContent = '⏹ Stop & attach';
      $('extraStatus').textContent = '🎙 Recording... (render me auto-duck + captions lagenge)';
    } catch (e) { toast($('extraStatus'), 'Mic permission nahi mila: ' + e.message); }
  };

  // ---------- compilation / supercuts ----------
  $('compileBtn').onclick = async () => {
    if (state.clips.length < 2) return toast($('compileStatus'), '2+ rendered clips select karo (Render complete → ☑ Compilation me shamil)');
    $('compileBtn').disabled = true;
    $('compileStatus').textContent = '🎞 Stitching clips...';
    try {
      const r = await fetch('/api/compile', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ files: state.clips, transition: $('transitionSelect').value }) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || 'Compilation failed');
      const poll = setInterval(async () => {
        const j = await (await fetch('/api/render/' + d.job)).json();
        if (j.status === 'done') {
          clearInterval(poll);
          $('compileBtn').disabled = false;
          $('resultVideo').src = j.url;
          $('resultVideo').load();
          $('downloadLink').href = j.url + '?download=1';
          $('downloadLink').download = 'clipzy-compilation-' + j.filename;
          $('resultCard').classList.remove('hidden');
          $('compileStatus').textContent = '✅ Compilation ready!';
          $('resultCard').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        } else if (j.status === 'error') {
          clearInterval(poll); $('compileBtn').disabled = false;
          $('compileStatus').textContent = '❌ ' + (j.error || 'Failed').slice(0, 120);
        }
      }, 2000);
    } catch (e) { $('compileBtn').disabled = false; toast($('compileStatus'), e.message); }
  };

  // ---------- Markdown + AI chat helpers ----------
  function markdownPack() {
    const p = state.project || {};
    const v = state.viral || {};
    const url = location.origin + '/';
    const lines = [
      `# Clipzy Project — ${p.title || state.pid}`,
      `Project URL: ${url} (Project ID: ${state.pid})`,
      `Duration: ${p.meta?.duration ? Math.round(p.meta.duration) + 's' : '?'}`,
      ``,
      `## Detected Moments`,
      ...(state.moments || []).map(m => `- ${m.start}s–${m.end}s | ${m.tag} | viral score ${m.score}${state.bookmarks.includes(m.id) ? ' ★' : ''}`),
      ``,
      `## Transcript (Whisper)`,
      (state.words || []).map(w => w.text).join(' ').slice(0, 1200),
      ``,
      `## Viral Caption Pack`,
      `Hook: ${v.hook || ''}`,
      `Title: ${v.title || ''}`,
      `Description: ${v.description || ''}`,
      `Hashtags: ${(v.hashtags || []).join(' ')}`,
    ];
    return lines.join('\n');
  }
  $('mdViewBtn').onclick = () => {
    const pre = $('mdPreview');
    pre.textContent = markdownPack();
    pre.classList.toggle('hidden');
  };
  $('mdCopyBtn').onclick = () => navigator.clipboard.writeText(markdownPack())
    .then(() => toast($('compileStatus'), '✅ Markdown copy ho gaya'));
  const chatPrompt = `Analyze this Clipzy video project and suggest the best viral clip angles, hooks and hashtags: ${location.origin}/ (Project ID: ${state.pid || 'none'})`;
  const chatUrls = {
    openChatgpt: 'https://chatgpt.com/?q=',
    openGemini: 'https://gemini.google.com/app?',
    openClaude: 'https://claude.ai/new?q=',
    openGrok: 'https://grok.com/?q=',
    openPerplexity: 'https://www.perplexity.ai/search?q=',
  };
  Object.entries(chatUrls).forEach(([id, base]) => {
    const el = $(id);
    if (!el) return;
    el.onclick = () => { el.href = base + encodeURIComponent(chatPrompt); };
  });

  // ---------- transcript export + source download ----------
  ['expTxt', 'expSrt', 'expVtt'].forEach(id => $(id).onclick = () => {
    if (!state.pid) return;
    const fmt = id.replace('exp', '').toLowerCase();
    const start = parseFloat($('startInput').value) || 0;
    const end = parseFloat($('endInput').value) || '';
    window.open(`/api/export/${state.pid}?format=${fmt}&start=${start}&end=${end}`, '_blank');
  });
  $('downloadSource').onclick = e => {
    if (!state.pid) { e.preventDefault(); return; }
    e.currentTarget.href = `/api/media/${state.pid}?download=1`;
  };

  // ---------- query prefill from /tools converter links ----------
  const qs = new URLSearchParams(location.search);
  if (qs.get('src') || qs.get('to')) {
    const to = qs.get('to');
    if (to === 'shorts') $('platformOptions').querySelector('[data-val="shorts"]')?.click();
    if (to === 'reels') $('platformOptions').querySelector('[data-val="reels"]')?.click();
    const preset = qs.get('preset');
    if (preset) document.querySelector(`[data-preset="${preset}"]`)?.click();
    if (qs.get('tool') === 'voiceover') document.querySelector('details.cookies-box:nth-of-type(2)')?.setAttribute('open', '');
    toast($('momentStatus'), `✅ ${(qs.get('src') || '').replace('_', ' ')} → ${(to || '9:16').replace('_', ' ')} tool selected — link/file daalo`);
  }
  const prefillUrl = qs.get('url');
  if (prefillUrl) { $('urlInput').value = prefillUrl; }

  // ---------- reanalyze helper ----------
  async function reanalyze(clipLen, maxClips, extra = {}) {
    if (!state.pid) return;
    const p = await (await fetch('/api/analyze/' + state.pid, { method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ clip_len: clipLen, max_clips: maxClips, ...extra }) })).json();
    if (p.error) return toast($('momentStatus'), p.error);
    $('workspace').classList.add('hidden');
    $('hero').classList.remove('hidden');
    showProgress(); setProgress(78, 'Re-analyzing moments...'); pollProject();
  }

  // ---------- preview mode + live 9:16 canvas ----------
  $('previewMode').querySelectorAll('button').forEach(b => b.onclick = () => {
    state.previewMode = b.dataset.pm;
    $('previewMode').querySelectorAll('button').forEach(x => x.classList.toggle('active', x === b));
    $('sourceVideo').classList.toggle('hidden', state.previewMode !== 'source');
    $('framedStage').classList.toggle('hidden', state.previewMode !== 'framed');
    drawFrame();
  });

  const canvas = $('frameCanvas'), ctx = canvas.getContext('2d');
  function drawFrame() {
    if (state.previewMode !== 'framed') return;
    const v = $('sourceVideo');
    const W = canvas.width, H = canvas.height;
    ctx.fillStyle = '#111114';
    ctx.fillRect(0, 0, W, H);
    if (!v.videoWidth) return;
    const ratio = { '9-16': 9 / 16, '1-1': 1, '16-9': 16 / 9 }[state.ratio];
    let cw, ch;
    if (ratio < v.videoWidth / v.videoHeight) {
      ch = v.videoHeight; cw = Math.min(v.videoWidth, Math.round(ch * ratio));
    } else {
      cw = v.videoWidth; ch = Math.min(v.videoHeight, Math.round(cw / ratio));
    }
    const focus = parseFloat($('focusRange').value) || 0.5;
    const sx = Math.max(0, Math.min(v.videoWidth - cw, (v.videoWidth - cw) * focus));
    const sy = Math.max(0, (v.videoHeight - ch) / 2);
    // blurred background
    ctx.save();
    ctx.filter = 'blur(24px) brightness(0.55)';
    const scale = Math.max(W / v.videoWidth, H / v.videoHeight);
    const bw = v.videoWidth * scale, bh = v.videoHeight * scale;
    ctx.drawImage(v, (W - bw) / 2, (H - bh) / 2, bw, bh);
    ctx.restore();
    // sharp foreground fills the frame canvas
    ctx.drawImage(v, sx, sy, cw, ch, 0, 0, W, H);
    updateCaptionPreview();
  }
  $('sourceVideo').addEventListener('timeupdate', drawFrame);
  $('sourceVideo').addEventListener('loadeddata', drawFrame);
  $('focusRange').addEventListener('input', () => { $('focusVal').textContent = Math.round($('focusRange').value * 100) + '%'; drawFrame(); });
  $('startInput').addEventListener('change', () => $('trimLabel').textContent = `(${fmt($('startInput').value)} – ${fmt($('endInput').value)})`);
  $('endInput').addEventListener('change', () => $('trimLabel').textContent = `(${fmt($('startInput').value)} – ${fmt($('endInput').value)})`);

  function updateCaptionPreview() {
    const t = $('sourceVideo').currentTime || 0;
    const words = state.words.length ? state.words : SAMPLE_WORDS;
    const active = words.filter(w => w.end > t - 0.5 && w.start < t + 4).slice(0, 4);
    const use = active.length ? active : words.slice(0, 3);
    const hl = $('hlColor').value;
    $('framedCaption').innerHTML = use.map((w, i) => `<span class="${i === 1 || (i === 0 && use.length === 1) ? 'hl' : ''}">${esc(w.text)}</span>`).join(' ');
    $('framedCaption').style.color = state.style === 'darkcard' ? '#fff' : '#fff';
    const boxH = $('framedBox').clientHeight || 460;
    $('framedCaption').style.bottom = Math.round((1 - parseFloat($('posRange').value)) * boxH * 0.6 + 24) + 'px';
    const hook = $('hookInput').value.trim();
    $('framedHook').textContent = hook;
    $('framedHook').classList.toggle('hidden', !hook);
  }
  function esc(s) { return String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
  $('hlColor').addEventListener('input', updateCaptionPreview);
  $('posRange').addEventListener('input', updateCaptionPreview);
  $('hookInput').addEventListener('input', updateCaptionPreview);

  // ---------- editor controls ----------
  document.querySelectorAll('#ratioOptions .opt').forEach(b => b.onclick = () => {
    document.querySelectorAll('#ratioOptions .opt').forEach(x => x.classList.remove('active'));
    b.classList.add('active');
    state.ratio = b.dataset.val;
    const box = $('framedBox');
    box.style.width = { '9-16': '259px', '1-1': '400px', '16-9': '440px' }[state.ratio];
    box.style.height = { '9-16': '460px', '1-1': '400px', '16-9': '248px' }[state.ratio];
    const [cw, ch] = { '9-16': [540, 960], '1-1': [720, 720], '16-9': [960, 540] }[state.ratio];
    canvas.width = cw; canvas.height = ch;
    drawFrame();
  });

  const grid = $('styleGrid');
  STYLES.forEach(([id, label, icon]) => {
    const b = document.createElement('button');
    b.className = 'style-btn' + (id === state.style ? ' active' : '');
    b.dataset.style = id;
    b.innerHTML = `<span class="sw">${icon}</span>${label}`;
    b.onclick = () => {
      state.style = id;
      grid.querySelectorAll('.style-btn').forEach(x => x.classList.toggle('active', x === b));
      updateCaptionPreview();
    };
    grid.appendChild(b);
  });

  // ---------- music library with categories ----------
  fetch('/api/music').then(r => r.json()).then(d => {
    state.tracks = d.tracks || [];
    const cats = ['All', ...Array.from(new Set(state.tracks.map(t => t.category || 'Cinematic')))];
    const catRow = document.createElement('div');
    catRow.className = 'tr-row';
    catRow.style.marginBottom = '8px';
    const list = $('musicList');
    catRow.innerHTML = cats.map(c => `<button class="btn btn-ghost btn-sm" data-cat="${esc(c)}">${esc(c)}</button>`).join('');
    list.parentNode.insertBefore(catRow, list);
    const renderList = cat => {
      list.innerHTML = '';
      const none = document.createElement('button');
      none.className = 'music-btn' + (!state.musicId ? ' active' : '');
      none.textContent = 'None';
      none.onclick = () => { state.musicId = ''; state.playingMusic = ''; state.audio.pause(); highlightMusic(); };
      list.appendChild(none);
      state.tracks.filter(t => cat === 'All' || t.category === cat).forEach(tr => {
        const b = document.createElement('button');
        b.className = 'music-btn';
        b.dataset.music = tr.id;
        b.title = `${tr.mood} · ${tr.bpm} BPM · ${tr.category}`;
        b.innerHTML = '▶ ' + esc(tr.name);
        b.onclick = () => {
          if (state.musicId === tr.id) { state.audio.pause(); state.musicId = ''; state.playingMusic = ''; }
          else {
            state.musicId = tr.id;
            state.audio.src = tr.url;
            state.audio.loop = true;
            state.audio.volume = parseFloat($('musicVol').value);
            state.audio.play().catch(() => {});
            state.playingMusic = tr.id;
          }
          highlightMusic();
        };
        list.appendChild(b);
      });
    };
    catRow.querySelectorAll('[data-cat]').forEach(b => b.onclick = () => {
      catRow.querySelectorAll('[data-cat]').forEach(x => x.classList.toggle('active', x === b));
      renderList(b.dataset.cat);
    });
    catRow.querySelector('[data-cat="All"]').classList.add('active');
    renderList('All');
    list.dataset.ready = '1';
  }).catch(() => {});
  function highlightMusic() {
    document.querySelectorAll('#musicList .music-btn').forEach(b => {
      const on = (b.dataset.music || '') === state.musicId;
      b.classList.toggle('active', on);
      b.classList.toggle('playing', on && state.playingMusic === state.musicId);
      if (b.dataset.music) b.innerHTML = (on && state.playingMusic ? '⏸ ' : '▶ ') + esc(state.tracks.find(t => t.id === b.dataset.music)?.name || b.dataset.music);
    });
  }
  $('musicVol').addEventListener('input', () => {
    state.audio.volume = parseFloat($('musicVol').value);
    $('musicVolVal').textContent = Math.round(state.audio.volume * 100) + '%';
  });

  // ---------- transcript ----------
  $('autoTranscribe').onclick = async () => {
    if (!state.pid) return;
    $('autoTranscribe').disabled = true;
    $('trStatus').textContent = '🎙 Whisper speech-to-text chal raha hai...';
    try {
      const r = await fetch('/api/transcribe/' + state.pid, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || 'Transcribe failed');
      state.words = d.words || [];
      $('trStatus').textContent = `✅ ${d.count} auto-synced words (Whisper)`;
      updateCaptionPreview();
    } catch (e) { toast($('trStatus'), e.message); }
    finally { $('autoTranscribe').disabled = false; }
  };
  $('srtFile').addEventListener('change', async e => {
    const f = e.target.files[0];
    if (!f) return;
    $('srtText').value = await f.text();
    $('applyTranscript').click();
  });
  $('applyTranscript').onclick = async () => {
    if (!state.pid) return;
    const text = $('srtText').value.trim();
    if (!text) return toast($('trStatus'), 'Pehle SRT/VTT text paste karo');
    try {
      const r = await fetch('/api/transcript/' + state.pid, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || 'Failed');
      state.words = d.words || [];
      $('trStatus').textContent = `✅ ${d.count} timed words synced`;
      updateCaptionPreview();
    } catch (e) { toast($('trStatus'), e.message); }
  };

  // ---------- competitor trends ----------
  $('analyzeCompetitors').onclick = async () => {
    const raw = $('competitorInput').value.trim();
    if (!raw) return toast($('competitorStatus'), 'Pehle competitor URL ya topic daalo');
    $('analyzeCompetitors').disabled = true;
    $('competitorStatus').textContent = '🔍 Public videos scan ho rahe hain...';
    $('competitorReport').classList.add('hidden');
    try {
      const r = await fetch('/api/competitors', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: raw, limit: 20 }) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || 'Analysis failed');
      const esc = s => String(s || '').replace(/[<>&"]/g, '');
      const chips = arr => (arr || []).map(x => `<span class="tag" style="margin:2px">${esc(x)}</span>`).join('');
      $('competitorReport').innerHTML = `
        <div class="panel-head" style="margin-top:6px"><strong>${d.count} videos analyzed</strong><span class="muted">ideal ≈ ${Math.round(d.ideal_duration)}s</span></div>
        <h5>Top keywords</h5><div>${chips(d.top_keywords)}</div>
        <h5>Trending hashtags</h5><div>${chips(d.top_hashtags)}</div>
        <h5>Hook patterns</h5><ul>${(d.patterns || []).map(p => `<li>${esc(p)}</li>`).join('')}</ul>
        <h5>Best performing</h5><ul>${(d.best_videos || []).slice(0, 5).map(v =>
          `<li>${v.url ? `<a href="${esc(v.url)}" target="_blank" rel="noopener">${esc(v.title)}</a>` : esc(v.title)} · ${(v.views || 0).toLocaleString('en-IN')} views · ${v.duration}s</li>`).join('')}</ul>
        <div class="tr-row" style="margin-top:10px"><button class="btn btn-ghost btn-sm" id="applyComp">✨ Apply to my clip</button></div>`;
      $('competitorReport').classList.remove('hidden');
      $('competitorStatus').textContent = `✅ ${d.count} videos se trends nikle`;
      $('applyComp').onclick = () => {
        const s = d.suggestions || {};
        if (s.hook_style) $('hookInput').value = s.hook_style;
        if (s.caption_style) {
          const btn = document.querySelector(`#styleGrid [data-style="${s.caption_style}"]`);
          if (btn) btn.click();
        }
        if (d.ideal_duration) {
          const start = parseFloat($('startInput').value) || 0;
          $('endInput').value = (start + Math.round(d.ideal_duration)).toFixed(1);
          $('endInput').dispatchEvent(new Event('change'));
        }
        loadViral();
        $('competitorStatus').textContent = '✅ Competitor suggestions clip par apply ho gaye';
      };
      state.competitors = d;
    } catch (e) { toast($('competitorStatus'), e.message); }
    finally { $('analyzeCompetitors').disabled = false; }
  };

  $('logoFile').addEventListener('change', async e => {
    const f = e.target.files[0];
    if (!f || !state.pid) return;
    const r = await fetch('/api/logo/' + state.pid, { method: 'POST', headers: { 'Content-Type': 'image/png' }, body: f });
    const d = await r.json();
    $('logoStatus').textContent = r.ok ? '✅ ' + f.name : (d.error || 'Upload failed');
  });

  // ---------- reanalyze / navigation ----------
  $('reanalyzeBtn').onclick = async () => {
    if (!state.pid) return;
    const p = await (await fetch('/api/analyze/' + state.pid, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ clip_len: parseFloat($('clipLen').value), max_clips: 6 }) })).json();
    if (p.error) return alert(p.error);
    $('workspace').classList.add('hidden');
    $('hero').classList.remove('hidden');
    showProgress();
    setProgress(78, 'Re-analyzing moments...');
    pollProject();
  };
  $('backHome').onclick = $('newProjectTop').onclick = () => {
    state.audio.pause();
    clearInterval(state.pollTimer); clearInterval(state.renderTimer);
    $('sourceVideo').pause();
    $('workspace').classList.add('hidden');
    $('marketing').classList.remove('hidden');
    $('hero').classList.remove('hidden');
    $('progressCard').classList.add('hidden');
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  // ---------- render ----------
  function baseSettings(start, end) {
    let pos = parseFloat($('posRange').value) || 0.78;
    if (state.platform === 'tiktok') pos = Math.min(pos, 0.68); // avoid TikTok right/bottom UI
    if (state.platform === 'reels') pos = Math.min(pos, 0.72);  // avoid IG Reels caption area
    return {
      start, end, ratio: state.ratio, style: state.style,
      focus: parseFloat($('focusRange').value) || 0.5,
      hl_color: $('hlColor').value,
      position: pos,
      speed: parseFloat($('speedSelect').value) || 1,
      bg: $('bgSelect').value,
      bg_color: $('bgColor').value,
      music_id: state.musicId,
      music_volume: parseFloat($('musicVol').value) || 0.22,
      hook: $('hookInput').value.trim(),
      hashtags: state.competitors?.suggestions?.hashtags || [],
      use_credits: !!(state.user && $('useCredits').checked),
    };
  }
  async function renderClip(start, end) {
    const settings = baseSettings(start, end);
    if (settings.end <= settings.start) throw new Error('End time start se bada hona chahiye');
    const r = await fetch('/api/render/' + state.pid, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(settings) });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || 'Render start failed');
    return d;
  }
  $('renderBtn').onclick = async () => {
    if (!state.pid) return;
    $('renderBtn').disabled = true;
    $('renderStatus').classList.remove('hidden');
    $('renderError').classList.add('hidden');
    $('resultCard').classList.add('hidden');
    setRender(0, 'Queueing render...');
    try {
      const d = await renderClip(parseFloat($('startInput').value) || 0, parseFloat($('endInput').value) || 20);
      pollRender(d.job);
    } catch (e) {
      setRender(0, 'Error');
      toast($('renderError'), e.message);
      $('renderBtn').disabled = false;
    }
  };
  function setRender(pct, stage) {
    $('renderBar').style.width = Math.min(100, pct) + '%';
    $('renderPct').textContent = Math.round(pct) + '%';
    $('renderStage').textContent = stage;
  }
  function pollRender(job) {
    clearInterval(state.renderTimer);
    state.renderTimer = setInterval(async () => {
      try {
        const j = await (await fetch('/api/render/' + job)).json();
        if (j.status === 'error') {
          clearInterval(state.renderTimer);
          setRender(0, 'Render failed');
          toast($('renderError'), j.error || 'Render failed');
          $('renderBtn').disabled = false;
          return;
        }
        setRender(j.progress || 0, j.stage || 'Rendering...');
        if (j.status === 'done') {
          clearInterval(state.renderTimer);
          $('renderBtn').disabled = false;
          $('resultVideo').src = j.url;
          $('resultVideo').load();
          $('downloadLink').href = j.url + '?download=1';
          $('downloadLink').download = 'clipzy-' + state.pid + '-' + j.filename;
          if (j.thumbnail) {
            $('thumbLink').href = j.thumbnail + '?download=1';
            $('thumbLink').download = 'clipzy-thumb-' + j.filename.replace('.mp4', '.jpg');
            $('thumbLink').classList.remove('hidden');
          } else $('thumbLink').classList.add('hidden');
          if (!$('includeClip').checked) {
            state.clips = state.clips.filter(c => c.filename !== j.filename);
          } else {
            state.clips = state.clips.filter(c => c.filename !== j.filename);
            state.clips.push({ pid: state.pid, filename: j.filename, title: state.project?.title || '' });
            $('compileStatus').textContent = `${state.clips.length} clips compilation ke liye ready`;
          }
          $('copyLinkBtn').onclick = () => {
            navigator.clipboard.writeText(location.origin + j.url).then(() => $('copyLinkBtn').textContent = '✅ Copied!');
            setTimeout(() => $('copyLinkBtn').textContent = 'Copy direct link', 1800);
          };
          state.lastClip = j.filename;
          if (j.viral) showViral(j.viral); else loadViral();
          $('resultCard').classList.remove('hidden');
          $('resultCard').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
      } catch (e) { /* retry */ }
    }, 700);
  }

  // ---------- real accounts, credits, Cashfree/Razorpay, rewarded ads ----------
  state.user = null;
  state.authTab = 'login';
  state.account = null;
  const loadAuth = async () => {
    try {
      const d = await (await fetch('/api/auth/me')).json();
      state.user = d.user || null;
      state.provider = d.provider || '';
      state.google = !!d.google;
      $('googleNote').textContent = state.google
        ? 'Google account se 1-click login · password nahi chahiye'
        : 'Google Sign-In keys set hote hi 1-click active ho jayega · abhi email se use karo';
      if (state.user) {
        $('authBtn').textContent = `👤 ${state.user.name.split(' ')[0]} · ${state.user.credits} cr`;
        $('priorityWrap').classList.remove('hidden');
        await loadAccount();
      } else {
        $('authBtn').textContent = '👤 Login / Sign up';
        $('priorityWrap').classList.add('hidden');
      }
    } catch (e) { /* offline */ }
  };
  const loadAccount = async () => {
    const r = await fetch('/api/account');
    if (!r.ok) return;
    const d = await r.json();
    state.account = d;
    state.provider = d.provider || '';
    $('balNum').textContent = d.user.credits;
    $('accName').textContent = d.user.name;
    $('accEmail').textContent = d.user.email;
    $('accPlan').textContent = d.user.plan;
    $('payProviderLabel').textContent = d.provider === 'cashfree' ? 'Cashfree · UPI + Cards'
      : d.provider === 'razorpay' ? 'Razorpay · UPI + Cards' : 'Cashfree / Razorpay';
    $('phoneWrap').classList.toggle('hidden', d.provider !== 'cashfree');
    if (d.user.phone) $('authPhone').value = d.user.phone;
    $('planCards').innerHTML = Object.entries(d.plans).map(([key, p]) =>
      `<div class="plan-card"><b>${esc(p.name)}</b><div class="price">${esc(p.price)}</div>` +
      `<small>${p.credits} credits · ${esc(p.tag)} · expire nahi</small>` +
      `<button class="btn btn-primary btn-sm" data-plan="${key}" ${d.provider ? '' : 'disabled'}>Buy credits</button></div>`
    ).join('');
    $('planCards').querySelectorAll('[data-plan]').forEach(b => b.onclick = () => buyPlan(b.dataset.plan));
    if (!d.provider) $('billingMsg').textContent = 'Cashfree / Razorpay merchant keys abhi set nahi hain — isliye Buy band hai. Free studio unlimited chal raha hai.';
    $('adStatusText').textContent = d.ads
      ? `Aaj ${d.ad.used}/${d.ad.limit} ads claim hue · ${d.ad.remaining} baqi (${d.ad.per_ad} credits/ad). Reward callback ad-network se aata hai.`
      : 'Rewarded ads abhi activate nahi hain (ad network / CLIPZY_AD_SECRET connect nahi hua). Free studio unlimited hai.';
    $('ledgerList').innerHTML = (d.ledger || []).map(l =>
      `<div class="ledger-row"><span>${esc(l.reason)}</span><b>${l.delta > 0 ? '+' : ''}${l.delta}</b></div>`
    ).join('') || '<div class="muted">Abhi koi credit activity nahi.</div>';
  };
  const loadScript = (src) => new Promise((res, rej) => {
    if ([...document.scripts].some(s => s.src === src)) return res();
    const s = document.createElement('script');
    s.src = src; s.onload = res; s.onerror = () => rej(new Error('Checkout SDK load nahi hua'));
    document.head.appendChild(s);
  });
  const verifyBilling = async body => {
    const v = await fetch('/api/billing/verify', { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const jd = await v.json();
    $('billingMsg').textContent = v.ok
      ? `✅ Payment verified! +${jd.credits} credits add ho gaye.`
      : (jd.error || 'Verification pending — webhook se confirm hoga.');
    await loadAuth();
    if (v.ok) toast($('billingMsg'), '✅ Credits ready!');
  };
  const buyPlan = async plan => {
    try {
      const body = { plan };
      if (state.provider === 'cashfree') body.phone = $('authPhone').value.trim();
      $('billingMsg').textContent = `⏳ ${(state.provider || 'Payment').toUpperCase()} order bana rahe hain...`;
      const r = await fetch('/api/billing/order', { method: 'POST',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || 'Order failed');
      if (d.provider === 'cashfree') {
        await loadScript('https://sdk.cashfree.com/js/v3/cashfree.js');
        const cf = window.Cashfree({ mode: d.mode });
        const res = await cf.checkout({ paymentSessionId: d.payment_session_id, redirectTarget: '_modal' });
        if (res?.error) {
          $('billingMsg').textContent = 'Checkout band hua ya error aaya. Payment webhook se verify hoga.';
          setTimeout(loadAuth, 3000);
        } else {
          await verifyBilling({ order_id: d.order_id, provider: 'cashfree' });
        }
      } else {
        await loadScript('https://checkout.razorpay.com/v1/checkout.js');
        const rz = new window.Razorpay({
          key: d.key_id, amount: d.amount, currency: d.currency,
          name: 'Clipzy Studio', description: `${d.name} · ${d.credits} credits (never expire)`,
          order_id: d.order_id,
          handler: resp => verifyBilling({ ...resp, provider: 'razorpay' }),
        });
        rz.on('payment.failed', e => toast($('billingMsg'), 'Payment failed: ' + (e.error?.description || 'try again')));
        rz.open();
      }
    } catch (e) { toast($('billingMsg'), e.message); }
  };
  const openAuth = async () => {
    $('authModal').classList.remove('hidden');
    if (state.user) {
      $('authModalTitle').textContent = 'My Account & Credits';
      $('authLoggedIn').classList.remove('hidden');
      $('authLoggedOut').classList.add('hidden');
      await loadAccount();
    } else {
      $('authModalTitle').textContent = 'Login / Sign up';
      $('authLoggedOut').classList.remove('hidden');
      $('authLoggedIn').classList.add('hidden');
    }
  };
  $('authBtn').onclick = openAuth;
  $('googleBtn').onclick = () => {
    if (state.google) location.href = '/api/auth/google/start';
    else toast($('authMsg'), 'Google Sign-In abhi configure nahi hai (CLIPZY_GOOGLE_CLIENT_ID / SECRET). Email se sign up kar sakte ho.');
  };
  $('closeAuth').onclick = () => $('authModal').classList.add('hidden');
  $('authModal').onclick = e => { if (e.target === $('authModal')) $('authModal').classList.add('hidden'); };
  document.querySelectorAll('[data-authtab]').forEach(b => b.onclick = () => {
    state.authTab = b.dataset.authtab;
    document.querySelectorAll('[data-authtab]').forEach(x => x.classList.toggle('active', x === b));
    $('nameFieldWrap').style.display = state.authTab === 'signup' ? '' : 'none';
    $('authSubmit').textContent = state.authTab === 'signup' ? 'Create account' : 'Login';
    $('authMsg').textContent = '';
  });
  $('authSubmit').onclick = async () => {
    $('authSubmit').disabled = true;
    try {
      const isSignup = state.authTab === 'signup';
      const body = { email: $('authEmail').value.trim(), password: $('authPass').value };
      if (isSignup) body.name = $('authName').value.trim();
      const r = await fetch('/api/auth/' + state.authTab, { method: 'POST',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || 'Auth failed');
      $('authPass').value = '';
      $('authMsg').textContent = '';
      await loadAuth();
      await openAuth();
      toast($('billingMsg'), `✅ Welcome ${d.user.name}!`);
    } catch (e) { toast($('authMsg'), e.message); }
    finally { $('authSubmit').disabled = false; }
  };
  $('logoutBtn').onclick = async () => {
    await fetch('/api/auth/logout', { method: 'POST' });
    $('authModal').classList.add('hidden');
    await loadAuth();
  };
  const gp = new URLSearchParams(location.search);
  if (gp.get('google') === 'ok') {
    history.replaceState({}, '', '/');
    loadAuth().then(openAuth);
  } else if (gp.get('google_error')) {
    const code = gp.get('google_error');
    history.replaceState({}, '', '/');
    toast($('authMsg'), code === 'google_not_configured'
      ? 'Google Sign-In abhi configure nahi hai — email se login/signup karo.'
      : 'Google sign-in verify nahi hua — dobara try karo ya email se login karo.');
    openAuth();
  } else loadAuth();
})();
