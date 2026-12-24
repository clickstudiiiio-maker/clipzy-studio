(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const STYLES = [
    ['karaoke', 'Karaoke', '🎤'], ['hype', 'Hype', '⚡'], ['thunder', 'Thunder', '🌩'],
    ['candy', 'Candy', '🍬'], ['minimal', 'Minimal', '◻'], ['neon', 'Neon', '💜'],
    ['cinematic', 'Cinema', '🎬'], ['lesson', 'Lesson', '📚'], ['punch', 'Punch', '💥'],
    ['darkcard', 'Darkcard', '🖤'], ['typewriter', 'Type', '⌨'], ['bounce', 'Bounce', '🟡'],
  ];
  const SAMPLE_WORDS = 'Yeh asli video clip hai animated captions ke saath'.split(' ').map((t, i) => ({ text: t, start: i * 0.55, end: (i + 1) * 0.55 }));

  const state = {
    pid: null, project: null, moments: [], selected: 0, ratio: '9-16',
    style: 'karaoke', musicId: '', tracks: [], words: [], viral: null, previewMode: 'source',
    pollTimer: null, renderTimer: null, audio: new Audio(), playingMusic: '',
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
    state.pollTimer = setInterval(async () => {
      try {
        const r = await fetch('/api/projects/' + state.pid);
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
        }
      } catch (e) { /* retry */ }
    }, 800);
  }

  // ---------- workspace ----------
  async function openProject(p) {
    state.project = p;
    state.moments = p.moments || [];
    state.words = p.words || [];
    state.selected = 0;
    $('hero').classList.add('hidden');
    $('marketing').classList.add('hidden');
    $('workspace').classList.remove('hidden');
    $('projId').textContent = p.id;
    $('projTitle').textContent = p.title || 'Video';
    const m = p.meta || {};
    $('projMeta').textContent = `${fmt(m.duration)} · ${m.width || '?'}×${m.height || '?'} · ${m.has_audio ? 'audio yes' : 'no audio'} · ${(m.size / 1048576).toFixed(1)} MB`;
    $('sourceVideo').src = '/api/media/' + p.id + '?t=' + Date.now();
    $('sourceVideo').load();
    $('resultCard').classList.add('hidden');
    $('viralPanel').classList.add('hidden');
    $('renderStatus').classList.add('hidden');
    $('trStatus').textContent = state.words.length ? `✅ ${state.words.length} auto-synced words (Whisper)` : 'No captions — Auto-transcribe dabao ya SRT/VTT daalo';
    renderMoments();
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
    $('momentCount').textContent = `(${state.moments.length} found)`;
    state.moments.forEach((mo, i) => {
      const d = document.createElement('div');
      d.className = 'moment' + (i === state.selected ? ' sel' : '');
      d.innerHTML = `<div class="moment-play">▶</div>
        <img src="/api/thumb/${state.pid}/${mo.thumb}" alt="Moment ${mo.index}" loading="lazy" />
        <div class="moment-body">
          <div class="moment-top"><span class="tag">${mo.tag}</span><span class="score">${mo.score}</span></div>
          <div class="moment-time">${fmt(mo.start)} – ${fmt(mo.end)} · ${(mo.end - mo.start).toFixed(0)}s</div>
        </div>`;
      d.onclick = () => selectMoment(i, true);
      el.appendChild(d);
    });
  }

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

  // ---------- music ----------
  fetch('/api/music').then(r => r.json()).then(d => {
    state.tracks = d.tracks || [];
    const list = $('musicList');
    const none = document.createElement('button');
    none.className = 'music-btn active';
    none.textContent = 'None';
    none.onclick = () => { state.musicId = ''; state.playingMusic = ''; state.audio.pause(); highlightMusic(); };
    list.appendChild(none);
    state.tracks.forEach(tr => {
      const b = document.createElement('button');
      b.className = 'music-btn';
      b.dataset.music = tr.id;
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
          const btn = document.querySelector(`#styleGrid [data-val="${s.caption_style}"]`);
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
  $('renderBtn').onclick = async () => {
    if (!state.pid) return;
    $('renderBtn').disabled = true;
    $('renderStatus').classList.remove('hidden');
    $('renderError').classList.add('hidden');
    $('resultCard').classList.add('hidden');
    setRender(0, 'Queueing render...');
    try {
      const settings = {
        start: parseFloat($('startInput').value) || 0,
        end: parseFloat($('endInput').value) || 20,
        ratio: state.ratio, style: state.style,
        focus: parseFloat($('focusRange').value) || 0.5,
        hl_color: $('hlColor').value,
        position: parseFloat($('posRange').value) || 0.78,
        speed: parseFloat($('speedSelect').value) || 1,
        bg: $('bgSelect').value,
        music_id: state.musicId,
        music_volume: parseFloat($('musicVol').value) || 0.22,
        hook: $('hookInput').value.trim(),
      };
      if (settings.end <= settings.start) throw new Error('End time start se bada hona chahiye');
      const r = await fetch('/api/render/' + state.pid, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(settings) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || 'Render start failed');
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
})();
