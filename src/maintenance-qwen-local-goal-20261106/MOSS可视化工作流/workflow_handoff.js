import { app } from '../../scripts/app.js';
import { api } from '../../scripts/api.js';
import { applyOptionalFix1 } from './workflow_fix1.js';
import { poseReferenceHint } from './pose_reference_helper.js';
import { bypassDisabledMossLoras } from './moss_optional_loras.js';

// Embedded helper avoids requiring a newly registered server route.
/* Standalone prompt handoff; does not access clipboard, storage, network, or queue. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.PromptForgeFill = api;
})(typeof globalThis === 'object' ? globalThis : this, function () {
  'use strict';

  const pending = new WeakMap();
  const destinations = Object.freeze({
    moss: Object.freeze({id: 4, type: 'CLIPTextEncode', widget: 'text'}),
    img2img: Object.freeze({id: 225, type: 'CLIPTextEncode', widget: 'text'}),
    qwen: Object.freeze({id: 104, type: 'TextEncodeQwenImage21', widget: 'prompt'})
  });

  function assertCombinedGraph(graph) {
    if (!graph || typeof graph.getNodeById !== 'function' ||
        graph.extra?.qwen_combined_version !== 1 ||
        graph.extra?.moss_qwen_combined_version !== 1 ||
        graph.getNodeById(8)?.type !== 'SaveImage' ||
        graph.getNodeById(108)?.type !== 'SaveImage' ||
        graph.getNodeById(141)?.type !== 'LoadImageOutput') {
      throw new Error('当前不是 MOSS 文生图与 Qwen 微调联合工作流。');
    }
  }

  function getTextWidget(graph, id, type, name) {
    const node = graph.getNodeById(id);
    if (!node || node.type !== type || !Array.isArray(node.widgets)) {
      throw new Error('提示词节点不存在或类型已变化，请重新打开联合工作流。');
    }
    const matches = node.widgets.filter(widget => widget && widget.name === name);
    if (matches.length !== 1 || typeof matches[0].value !== 'string') {
      throw new Error('提示词输入框不可用或不唯一，请重新打开联合工作流。');
    }
    return {node, widget: matches[0]};
  }

  // The caller is responsible for displaying preview and obtaining user consent.
  // The ticket retains the exact graph, widget, previous value, and final text.
  function prepare(graph, destination, text) {
    assertCombinedGraph(graph);
    const target = destinations[destination];
    if (!target) throw new Error('请选择 MOSS 文生图、MOSS 图生图或 Qwen 微调。');
    if (typeof text !== 'string' || text.trim().length === 0) {
      throw new Error('提示词为空，请先填写内容。');
    }
    const current = getTextWidget(graph, target.id, target.type, target.widget);
    const negativeId = destination === 'moss' ? 202 : destination === 'img2img' ? 226 : null;
    const negative = negativeId === null ? null
      : getTextWidget(graph, negativeId, 'CLIPTextEncode', 'text');
    const negativeValue = negative?.widget.value;
    const ticket = Object.freeze({
      destination,
      preview: text,
      previous: current.widget.value,
      // This is an informational warning only. The negative prompt is never changed.
      negativeHasNsfw: typeof negativeValue === 'string' && /(^|[^a-z0-9_])nsfw([^a-z0-9_]|$)/i.test(negativeValue)
    });
    pending.set(ticket, {graph, target, current, negative, negativeId, negativeValue, text});
    return ticket;
  }

  function confirm(graph, ticket, userConfirmed) {
    if (userConfirmed !== true) throw new Error('请先确认预览，再填入提示词。');
    const state = ticket && pending.get(ticket);
    if (!state) throw new Error('预览已失效，请重新预览。');
    if (graph !== state.graph) throw new Error('画布已切换，请重新预览。');
    assertCombinedGraph(graph);
    const current = getTextWidget(graph, state.target.id, state.target.type, state.target.widget);
    if (current.node !== state.current.node || current.widget !== state.current.widget ||
        current.widget.value !== ticket.previous) {
      throw new Error('目标提示词已变化，请重新预览，避免覆盖新内容。');
    }
    if (state.negative) {
      const negative = getTextWidget(graph, state.negativeId, 'CLIPTextEncode', 'text');
      if (negative.node !== state.negative.node || negative.widget !== state.negative.widget ||
          negative.widget.value !== state.negativeValue) {
        throw new Error('负面提示词已变化，请重新预览。');
      }
    }
    // Consume first: the same confirmation cannot be replayed.
    pending.delete(ticket);
    current.widget.value = state.text;
    try { graph.setDirtyCanvas?.(true, true); } catch (_) { /* UI refresh is optional. */ }
    return state.text;
  }

  return Object.freeze({prepare, confirm});
});


let resetReferenceChoices = () => {};
let resetFixChoice = () => {};
let resetWaiStyleChoice = () => {};
let resetImgScaleChoice = () => {};

function isCombinedGraph() {
  const g = app.graph;
  return g && g.extra?.qwen_combined_version === 1 &&
    g.getNodeById(8)?.type === 'SaveImage' &&
    g.getNodeById(108)?.type === 'SaveImage' &&
    g.getNodeById(141)?.type === 'LoadImageOutput';
}

function focusStage(id) {
  if (!isCombinedGraph()) return false;
  const node = app.graph.getNodeById(id);
  const canvas = app.canvas;
  const element = canvas?.canvas || app.canvasEl;
  if (!node || !canvas?.ds || !element?.getBoundingClientRect) return false;
  const rect = element.getBoundingClientRect();
  if (!rect.width || !rect.height) return false;
  const w = node.size?.[0] || 660, h = node.size?.[1] || 640;
  let scale = Math.max(0.42, Math.min(0.72, (rect.width - 80) / (w + 60), (rect.height - 90) / (h + 40)));
  let leftSafe = 0, refLeft = null;
  if (id === 104 && app.graph.extra?.qwen_multi_version === 1) {
    const refs = [142, 143].map(n => app.graph.getNodeById(n)).filter(n => n?.pos);
    const panel = document.querySelector?.('[data-qwen-combined="1"]');
    const panelRect = panel?.getBoundingClientRect?.();
    if (refs.length && panelRect?.width > 0) {
      refLeft = Math.min(...refs.map(n => n.pos[0]));
      leftSafe = Math.min(rect.width * 0.48, Math.max(0, panelRect.right - rect.left) + 16);
      const span = node.pos[0] + w - refLeft;
      if (span > 0) scale = Math.max(0.35, Math.min(scale, (rect.width - leftSafe - 24) / span));
    }
  }
  canvas.ds.scale = scale;
  let offsetX = rect.width / (2 * scale) - (node.pos[0] + w / 2);
  if (refLeft !== null && (refLeft + offsetX) * scale < leftSafe)
    offsetX += (leftSafe - (refLeft + offsetX) * scale) / scale;
  canvas.ds.offset = [offsetX, rect.height / (2 * scale) - (node.pos[1] + h / 2)];
  canvas.setDirty?.(true, true);
  return true;
}


// Only metadata already present on the selected node's browser preview is
// used. Do not fetch, decode, record, or transmit the selected image here.
function img2imgDisplayedSize(node, widget, locationHref) {
  try {
    const selected = typeof widget?.value === 'string' ? widget.value.trim() : '';
    if (!selected) return null;
    const annotation = selected.match(/\s\[(input|output|temp)\]$/);
    const type = annotation ? annotation[1] : 'input';
    const path = annotation ? selected.slice(0, annotation.index) : selected;
    const parts = path.replace(/\\/g, '/').split('/');
    const filename = parts.pop(), subfolder = parts.join('/');
    if (!filename || parts.some(p => !p || p === '.' || p === '..')) return null;
    const base = new URL(locationHref);
    if (!Array.isArray(node?.imgs)) return null;
    for (const img of node.imgs) {
      const src = img?.currentSrc || img?.src;
      if (!src || img.complete === false) continue;
      const u = new URL(src, base);
      if (u.origin !== base.origin || !/^\/(?:api\/)?view$/.test(u.pathname)) continue;
      // ComfyUI may send the widget value verbatim (including " [output]")
      // as filename; its /view route treats that suffix as overriding type.
      const query = u.searchParams.get('filename') || '';
      const queryAnnotation = query.match(/\s\[(input|output|temp)\]$/);
      const queryType = queryAnnotation ? queryAnnotation[1] : (u.searchParams.get('type') || 'output');
      const queryPath = queryAnnotation ? query.slice(0, queryAnnotation.index) : query;
      const queryFilename = queryPath.replace(/\\/g, '/').split('/').pop();
      if (u.searchParams.has('preview') || queryFilename !== filename ||
          (u.searchParams.get('subfolder') || '').replace(/^\/+|\/+$/g, '') !== subfolder ||
          queryType !== type) continue;
      const width = Number(img.naturalWidth), height = Number(img.naturalHeight);
      if (Number.isSafeInteger(width) && Number.isSafeInteger(height) && width > 0 && height > 0)
        return {width, height};
    }
  } catch (_) { /* Unavailable or unverifiable metadata is not a guess. */ }
  return null;
}

// This panel is restricted to our marked combined workflow. It uses ComfyUI's
// ordinary partial execution and /free endpoints; no resource gate is bypassed.
app.registerExtension({
  name: 'qwen.local.combined-handoff',
  afterLoadGraph() {
    resetReferenceChoices();
    resetFixChoice();
    resetWaiStyleChoice();
    resetImgScaleChoice();
    if (!isCombinedGraph()) return;
    const node = app.graph.getNodeById(4);
    const element = app.canvas?.canvas || app.canvasEl;
    if (!node || !element?.addEventListener) return;
    let userMoved = false;
    const markMoved = () => { userMoved = true; };
    element.addEventListener('pointerdown', markMoved);
    element.addEventListener('wheel', markMoved, {passive:true});
    // Template loads fit the whole graph asynchronously. Focus once after
    // that fit, unless the user has already begun interacting with the canvas.
    setTimeout(() => {
      element.removeEventListener('pointerdown', markMoved);
      element.removeEventListener('wheel', markMoved);
      if (!userMoved && isCombinedGraph() && app.graph.getNodeById(4) === node) focusStage(4);
    }, 350);
  },
  async setup() {
    const panel = document.createElement('div');
    panel.dataset.qwenCombined = '1';
    Object.assign(panel.style, {
      position:'fixed', left:'12px', bottom:'12px', zIndex:'1000',
      boxSizing:'border-box', padding:'10px', borderRadius:'10px',
      maxHeight:'calc(100vh - 24px)', overflowY:'auto',
      width:'min(320px, calc(100vw - 24px))', color:'#f4f6f8',
      background:'rgba(29,33,39,.97)', boxShadow:'0 4px 18px #0008',
      border:'1px solid #ffffff24', font:'13px sans-serif', display:'none',
    });
    const title = document.createElement('div');
    title.textContent = '文生图 → 连续微调';
    title.style.cssText = 'display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:14px;font-weight:bold;margin-bottom:8px';
    const collapse = document.createElement('button');
    collapse.textContent = '收起';
    collapse.title = '收起或展开操作面板';
    collapse.style.cssText = 'flex:none;padding:3px 8px;border:1px solid #ffffff36;border-radius:5px;background:#ffffff12;color:#f4f6f8;font:12px sans-serif;cursor:pointer';
    title.append(collapse);
    panel.append(title);
    const row = document.createElement('div');
    row.style.cssText = 'display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px';
    panel.append(row);
    function button(label, action, primary = false) {
      const b = document.createElement('button');
      b.textContent = label;
      b.style.cssText = 'min-width:0;padding:7px 5px;border-radius:6px;cursor:pointer;font:13px sans-serif;' +
        (primary ? 'border:1px solid #53aebd;background:#226575;color:#fff;' :
                   'border:1px solid #ffffff30;background:#ffffff0c;color:#ecf0f3;');
      b.addEventListener('click', action);
      row.append(b);
      return b;
    }
    const status = document.createElement('div');
    status.style.cssText = 'margin-top:8px;color:#cbd5df;line-height:1.45;overflow-wrap:anywhere';
    status.textContent = '先写文生图提示词，再点“生成底图”。';
    function say(text) { status.textContent = text; status.title = text; }
    let collapsed = false;
    collapse.addEventListener('click', () => {
      collapsed = !collapsed;
      row.style.display = collapsed ? 'none' : 'grid';
      status.style.whiteSpace = collapsed ? 'nowrap' : 'normal';
      status.style.overflow = collapsed ? 'hidden' : 'visible';
      status.style.textOverflow = collapsed ? 'ellipsis' : 'clip';
      panel.style.width = collapsed ? 'min(250px, calc(100vw - 24px))' : 'min(320px, calc(100vw - 24px))';
      collapse.textContent = collapsed ? '展开' : '收起';
    });
    let pending = null;
    let capturing = null;
    let scaleAdmissionPending = false;
    let confirmed = null;
    const early = new Map();
    function active() { return isCombinedGraph(); }
    const memoryInfo = document.createElement('div');
    memoryInfo.dataset.qwenMemoryStatus = '1';
    memoryInfo.style.cssText = 'margin-top:7px;color:#b8c8d9;line-height:1.4;overflow-wrap:anywhere;font-size:12px';
    memoryInfo.textContent = '内存状态：等待读取';
    // Paste-only helper: never opens the generator, reads the clipboard,
    // requests an external URL, changes negative prompts, or queues a task.
    const promptHelper = document.createElement('details');
    promptHelper.dataset.promptForgeHelper = '1';
    promptHelper.style.cssText = 'margin-top:8px;padding:7px;border:1px solid #ffffff30;border-radius:6px';
    const promptSummary = document.createElement('summary');
    promptSummary.textContent = '提示词助手（粘贴并预览）';
    promptSummary.style.cssText = 'cursor:pointer;font-weight:bold';
    const promptIntro = document.createElement('div');
    promptIntro.textContent = '在提示词工具中复制，粘贴到这里；预览并确认后才覆盖目标节点。';
    promptIntro.style.cssText = 'margin:6px 0;color:#cbd5df;line-height:1.4';
    const promptInput = document.createElement('textarea');
    promptInput.dataset.promptForgeInput = '1';
    promptInput.placeholder = '在此粘贴最终提示词';
    promptInput.style.cssText = 'box-sizing:border-box;width:100%;min-height:90px;resize:vertical;background:#13171d;color:#fff;border:1px solid #ffffff40;border-radius:4px;padding:6px';
    const promptActions = document.createElement('div');
    promptActions.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;margin-top:6px';
    const promptStatus = document.createElement('div');
    promptStatus.dataset.promptForgeStatus = '1';
    promptStatus.style.cssText = 'margin-top:5px;color:#cbd5df;line-height:1.4;white-space:pre-wrap';
    const promptReview = document.createElement('div');
    promptReview.dataset.promptForgeReview = '1';
    promptReview.style.cssText = 'display:none;margin-top:7px';
    const promptReviewTitle = document.createElement('div');
    promptReviewTitle.dataset.promptForgeReviewTitle = '1';
    promptReviewTitle.style.cssText = 'font-weight:bold;color:#ffe5aa';
    const promptPreview = document.createElement('pre');
    promptPreview.dataset.promptForgePreview = '1';
    promptPreview.style.cssText = 'max-height:140px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;background:#13171d;padding:6px';
    const promptReviewActions = document.createElement('div');
    promptReviewActions.style.cssText = 'display:flex;gap:6px';
    let promptTicket = null;
    function resetPromptReview() {
      promptTicket = null;
      promptReview.style.display = 'none';
      promptPreview.textContent = '';
      promptReviewTitle.textContent = '';
    }
    function promptButton(label, callback, container, dataName) {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = label;
      b.dataset[dataName] = '1';
      b.style.cssText = 'flex:1;padding:6px;border:1px solid #ffffff40;border-radius:5px;background:#ffffff12;color:#fff;cursor:pointer';
      b.addEventListener('click', callback);
      container.append(b);
      return b;
    }
    function promptDestinationLabel(destination) {
      return destination === 'moss' ? ' MOSS 文生图' : destination === 'img2img' ? ' MOSS 图生图' : ' Qwen 微调';
    }
    function preparePrompt(destination) {
      resetPromptReview();
      try {
        promptTicket = globalThis.PromptForgeFill.prepare(app.graph, destination, promptInput.value);
        promptReviewTitle.textContent = '确认覆盖' + promptDestinationLabel(destination) + '提示词？';
        promptPreview.textContent = promptTicket.preview;
        promptStatus.textContent = promptTicket.negativeHasNsfw
          ? '提示：当前 MOSS 负面提示词含 nsfw，可能与成人向描述冲突；不会自动修改。'
          : '请检查下方最终文本；原提示词将在确认后被替换。';
        promptReview.style.display = 'block';
      } catch (error) {
        promptStatus.textContent = error?.message || String(error);
      }
    }
    promptButton('预览填入 MOSS', () => preparePrompt('moss'), promptActions, 'promptForgeMoss');
    promptButton('预览填入 Qwen', () => preparePrompt('qwen'), promptActions, 'promptForgeQwen');
    promptButton('预览填入图生图', () => preparePrompt('img2img'), promptActions, 'promptForgeImg2img');
    promptButton('确认覆盖', () => {
      try {
        if (!promptTicket || promptInput.value !== promptTicket.preview)
          throw new Error('输入内容已变化，请重新预览。');
        const destination = promptTicket?.destination;
        globalThis.PromptForgeFill.confirm(app.graph, promptTicket, true);
        resetPromptReview();
        promptStatus.textContent = '已填入' + promptDestinationLabel(destination) + '提示词；请自行检查后生图。';
      } catch (error) {
        resetPromptReview();
        promptStatus.textContent = error?.message || String(error);
      }
    }, promptReviewActions, 'promptForgeConfirm');
    promptButton('取消', () => { resetPromptReview(); promptStatus.textContent = '已取消，原提示词未改变。'; }, promptReviewActions, 'promptForgeCancel');
    promptInput.addEventListener('input', () => { resetPromptReview(); promptStatus.textContent = ''; });
    promptReview.append(promptReviewTitle, promptPreview, promptReviewActions);
    promptHelper.append(promptSummary, promptIntro, promptInput, promptActions, promptStatus, promptReview);
    const recordInfo = document.createElement('div');
    recordInfo.dataset.waiRecordStatus = '1';
    recordInfo.style.cssText = 'display:none;margin-top:7px;color:#b8c8d9;line-height:1.4;white-space:pre-line;overflow-wrap:anywhere;font-size:12px';
    const recordStates = new Map();
    function isWaiGraph(graph) { return graph?.extra?.moss_qwen_combined_version === 1; }
    function renderRecordStatus() {
      const values = [...recordStates.values()].filter(v => v.graph === app.graph).slice(-4);
      recordInfo.textContent = values.map(v => (v.target === '8' ? '底图' : v.target === '224' ? 'MOSS 图生图' : '微调') + '记录：' + v.text).join('\n');
    }
    function recordStatus(item, text) {
      if (!recordStates.has(item.id)) recordStates.set(item.id, {graph:item.graph, target:item.target, text});
      else recordStates.get(item.id).text = text;
      while (recordStates.size > 100) recordStates.delete(recordStates.keys().next().value);
      renderRecordStatus();
    }
    async function confirmWaiRecord(item) {
      recordStatus(item, '正在核对…');
      for (let attempt = 0; attempt < 30; attempt++) {
        try {
          const response = await api.fetchApi('/qwen-local/wai-record/' + encodeURIComponent(item.id), {cache:'no-store'});
          if (!response.ok) throw Error('status unavailable');
          const result = await response.json();
          if (['success', 'failed', 'interrupted', 'rejected', 'interrupted_or_unknown'].includes(result.state)) {
            if (typeof result.relative_record_path !== 'string' || !result.relative_record_path.startsWith('.moss-run-records/'))
              throw Error('invalid record reference');
            recordStatus(item, '已保存（' + result.relative_record_path + '）');
            return;
          }
          if (result.state === 'record_failed') {
            recordStatus(item, '写入失败，请检查保存位置；图片可能已保存。');
            return;
          }
        } catch (_) {
          // A brief startup/shutdown race is allowed, but a persistent failure
          // is shown explicitly instead of claiming the record was saved.
        }
        await new Promise(resolve => setTimeout(resolve, 500));
      }
      recordStatus(item, '状态暂不可用，请检查保存位置的 .moss-run-records。');
    }
    // Policy text only: actual cache eligibility is always decided by the
    // service when it receives the execution graph, never by this browser.
    function mossMemoryStatus(physical, commit) {
      const gib = value => (value / 1024**3).toFixed(2);
      const commitStatus = commit >= 8 * 1024**3 ? '已达' : '不足';
      return `物理可用 ${gib(physical)} GiB\n系统提交余量 ${gib(commit)} GiB（8 GiB 门槛${commitStatus}）` +
        '\n本实例需要 8 GiB 可用物理内存与 8 GiB 系统提交余量。' +
        '\n冷启动、改词、启用或更换角色 LoRA、配置变化和 Qwen 微调需要物理 8 GiB；提交余量始终需 8 GiB。' +
        '\n释放模型后可以继续提交下一项任务。';
    }
    function mossSubmissionHint() {
      return 'MOSS 任务未提交。可用物理内存和系统提交余量均需至少 8 GiB。';
    }
    let memoryReading = false;
    let releaseRequestedAt = 0;
    async function refreshMemory() {
      if (!active() || memoryReading || typeof api.fetchApi !== 'function') return;
      memoryReading = true;
      try {
        const response = await api.fetchApi('/qwen-local/memory', {cache:'no-store'});
        if (!response.ok) throw Error('status unavailable');
        const info = await response.json();
        const physical = info.physical_available_bytes;
        const commit = info.system_commit_headroom_bytes;
        const gate = info.physical_submit_gate_bytes;
        if (![physical, commit, gate].every(v => Number.isFinite(v) && v >= 0) || gate !== 8 * 1024**3)
          throw Error('invalid status');
        const gib = value => (value / 1024**3).toFixed(2);
        const gateStatus = physical >= gate ? '已达' : '不足';
        const commitStatus = commit >= gate ? '已达' : '不足';
        const wai = isWaiGraph(app.graph) || app.graph?.extra?.moss_qwen_combined_version === 1;
        let text = wai ? mossMemoryStatus(physical, commit) :
          `物理可用 ${gib(physical)} GiB（8 GiB 门槛${gateStatus}）\n系统提交余量 ${gib(commit)} GiB`;
        if (releaseRequestedAt) {
          const elapsed = Date.now() - releaseRequestedAt;
          if (physical >= gate && (!wai || commit >= gate)) {
            text += wai ? '\n已达完整 8 GiB 准入所需余量；释放可能仍在进行。' : '\n物理可用已达到门槛；释放可能仍在进行。';
            releaseRequestedAt = 0;
          } else if (elapsed >= 30000) {
            text += wai ? '\n释放请求已发出，但仍有内存指标不足 8 GiB。' : '\n释放请求已发出，但物理可用仍不足 8 GiB。';
            releaseRequestedAt = 0;
          } else {
            text += '\n已请求释放，等待物理可用内存变化……';
          }
        }
        memoryInfo.textContent = text;
      } catch (_) {
        memoryInfo.textContent = isWaiGraph(app.graph) ? '内存状态暂不可用；提交余量 8 GiB 门槛不变，物理准入由服务端判定。' : '内存状态暂不可用；8 GiB 提交门槛不变。';
      } finally {
        memoryReading = false;
      }
    }
    function multiActive() {
      return active() && app.graph.extra?.qwen_multi_version === 1 &&
        app.graph.getNodeById(142)?.type === 'LoadImage' &&
        app.graph.getNodeById(143)?.type === 'LoadImage';
    }
    // Reference images are opt-in; unselected links are removed only from the
    // API graph submitted for this run, never from the user's canvas.
    const refBox = document.createElement('div');
    refBox.style.cssText = 'margin-top:8px;padding-top:7px;border-top:1px solid #ffffff24;display:none';
    const refTitle = document.createElement('div');
    refTitle.textContent = '可选参考图：先在画布上传，再勾选启用';
    refTitle.style.cssText = 'font-weight:bold;margin-bottom:4px';
    refBox.append(refTitle);
    function refChoice() {
      const label = document.createElement('label');
      label.style.cssText = 'display:flex;align-items:center;gap:5px;margin:4px 0;cursor:pointer';
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.dataset.qwenReference = '1';
      check.checked = false;
      const text = document.createElement('span');
      text.style.cssText = 'overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
      label.append(check);
      label.append(text);
      refBox.append(label);
      return {check,text};
    }
    const refA = refChoice(), refB = refChoice();
    const qwenSummary = document.createElement('div');
    qwenSummary.dataset.qwenSubmitSummary = '1';
    qwenSummary.style.cssText = 'display:none;margin-top:7px;color:#d1dfef;line-height:1.45';
    function setQwenSummary(refs, fix, available) {
      if (!available) {
        qwenSummary.textContent = 'Qwen：当前画布未启用参考图面板，请检查编辑节点。';
        return;
      }
      const a = !!refs?.[0]?.enabled, b = !!refs?.[1]?.enabled;
      const fixAvailable = app.graph?.getNodeById(36)?.type === 'LoraLoaderModelOnly' &&
        app.graph?.getNodeById(106)?.type === 'KSampler';
      qwenSummary.textContent = 'Qwen 当前选择：参考 A ' + (a ? '开（图片2）' : '关') +
        '；参考 B ' + (b ? ('开（图片' + (a ? '3' : '2') + '）') : '关') +
        '；Fix1 ' + (!fixAvailable ? '不可用' : fix ? '开' : '关') + '。提交时仍会检查节点和所选图片；重新加载画布后开关默认关闭。';
    }

    const fixBox = document.createElement('label');
    fixBox.style.cssText = 'margin-top:8px;display:none;align-items:center;gap:6px;cursor:pointer';
    const fixCheck = document.createElement('input');
    fixCheck.type = 'checkbox';
    fixCheck.dataset.qwenFix1 = '1';
    fixCheck.checked = false;
    const fixText = document.createElement('span');
    fixText.textContent = '微调使用 Fix1（默认关闭）';
    fixBox.append(fixCheck);
    fixBox.append(fixText);
    const styleBox = document.createElement('label');
    styleBox.style.cssText = 'margin-top:8px;display:none;align-items:center;gap:6px;cursor:pointer';
    const styleCheck = document.createElement('input');
    styleCheck.type = 'checkbox';
    styleCheck.dataset.waiScopedOft = '1';
    const styleText = document.createElement('span');
    styleText.textContent = '鬼针草风格 OFT（可选，0.35）';
    styleBox.append(styleCheck, styleText);
    // MOSS adapters are ordinary canvas nodes.  Their strengths are the
    // authoritative, serialized state; the checkbox merely sets a strength
    // to zero or restores its last nonzero value for this open graph.
    const mossBox = document.createElement('div');
    mossBox.dataset.mossLoraControls = '1';
    mossBox.style.cssText = 'display:none;margin-top:8px;border-top:1px solid #ffffff24;padding-top:6px;line-height:1.5';
    const mossHeading = document.createElement('div');
    mossHeading.textContent = 'MOSS 文生图／图生图共享 LoRA（强度可在节点调整）';
    mossBox.append(mossHeading);
    const mossLast = new WeakMap();
    const mossControls = [];
    for (const [id, label, fallback] of [[213,'鬼针草',0.5],[214,'Alba',0.5],[215,'Detail',0.4],[216,'角色 LoRA',0.6]]) {
      const line = document.createElement('label');
      line.style.cssText = 'display:flex;align-items:center;gap:6px;cursor:pointer';
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.dataset.mossLoraNode = String(id);
      const text = document.createElement('span');
      line.append(check, text);
      mossBox.append(line);
      check.addEventListener('change', () => {
        const node = app.graph?.getNodeById(id);
        const widget = node?.widgets?.find(w => w.name === 'strength_model');
        if (!node || !widget || node.type !== 'LoraLoaderModelOnly') {
          say('找不到对应 LoRA 节点，请重新打开 MOSS 工作流。');
          return;
        }
        const file = node.widgets.find(w => w.name === 'lora_name')?.value;
        if (check.checked && (typeof file !== 'string' || !file.trim())) {
          check.checked = false;
          say('请先在对应节点中选择 LoRA 文件，然后启用。');
          return;
        }
        let remembered = mossLast.get(app.graph);
        if (!remembered) { remembered = {}; mossLast.set(app.graph, remembered); }
        const old = Number(widget.value);
        if (old !== 0 && Number.isFinite(old)) remembered[id] = old;
        widget.value = check.checked ? (remembered[id] ?? fallback) : 0;
        app.graph.setDirtyCanvas?.(true, true);
      });
      mossControls.push({id, label, check, text});
    }
    const roleLocate = document.createElement('button');
    roleLocate.textContent = '选择角色 LoRA / 调整强度';
    roleLocate.style.cssText = 'padding:4px 7px;border:1px solid #ffffff30;border-radius:5px;background:#ffffff0c;color:#ecf0f3;cursor:pointer';
    roleLocate.addEventListener('click', () => focusStage(216));
    mossBox.append(roleLocate);
    resetWaiStyleChoice = () => { styleCheck.checked = false; };
    resetFixChoice = () => { fixCheck.checked = false; };
    resetReferenceChoices = () => {
      refA.check.checked = false;
      refB.check.checked = false;
    };
    function refFilename(id) {
      return app.graph?.getNodeById(id)?.widgets?.find(w => w.name === 'image')?.value;
    }
    function updateRefLabels() {
      const a = !!refA.check.checked, b = !!refB.check.checked;
      const show = (id) => {
        const value = refFilename(id);
        return typeof value === 'string' && value ? value : '未选择图片';
      };
      refA.text.textContent = (a ? '参考 A（本次图片2）：' : '参考 A（未启用）：') + show(142);
      refB.text.textContent = (b ? `参考 B（本次图片${a ? 3 : 2}）：` : '参考 B（未启用）：') + show(143);
      refA.text.title = refA.text.textContent;
      refB.text.title = refB.text.textContent;
      if (poseHint.dataset.poseKey && poseHint.dataset.poseKey !== poseKey()) {
        poseHint.value = '';
        poseHint.style.display = 'none';
        poseHint.dataset.poseKey = '';
      }
    }
    refA.check.addEventListener('change', updateRefLabels);
    refB.check.addEventListener('change', updateRefLabels);
    const poseHelpRow = document.createElement('div');
    poseHelpRow.style.cssText = 'display:flex;gap:6px;margin-top:6px';
    const poseHint = document.createElement('textarea');
    poseHint.readOnly = true;
    poseHint.rows = 4;
    poseHint.placeholder = '点击按钮生成可复制的姿势提示';
    poseHint.style.cssText = 'display:none;box-sizing:border-box;width:100%;margin-top:5px;padding:5px;color:#f4f6f8;background:#13171c;border:1px solid #ffffff36;border-radius:5px;resize:vertical';
    function poseKey() {
      return JSON.stringify([!!refA.check.checked, !!refB.check.checked, refFilename(142), refFilename(143)]);
    }
    function addPoseButton(label, ref) {
      const b = document.createElement('button');
      b.textContent = label;
      b.style.cssText = 'flex:1;padding:5px 3px;border:1px solid #ffffff30;border-radius:5px;background:#ffffff0c;color:#ecf0f3;cursor:pointer';
      b.addEventListener('click', () => {
        const selected = ref === 'A' ? refA : refB;
        if (!selected.check.checked) { say('请先勾选要作为姿势参考的 ' + ref + ' 图。'); return; }
        const filename = refFilename(ref === 'A' ? 142 : 143);
        if (typeof filename !== 'string' || !filename.trim() || filename.replace(/ \[(?:input|output|temp)\]$/, '') === 'Qwen_edit_example.png') {
          say('请先在参考 ' + ref + ' 节点上传或选择图片。'); return;
        }
        const index = ref === 'A' ? 2 : (refA.check.checked ? 3 : 2);
        poseHint.value = poseReferenceHint(index);
        poseHint.dataset.poseKey = poseKey();
        poseHint.style.display = 'block';
        poseHint.select();
        say('已选中建议文字，可复制到微调提示词；如原文字要求“姿势不变”，请自行去掉。');
      });
      poseHelpRow.append(b);
    }
    addPoseButton('姿势参考用 A', 'A');
    addPoseButton('姿势参考用 B', 'B');
    refBox.append(poseHelpRow);
    refBox.append(poseHint);
    function imageWidget(graph = app.graph) {
      return graph?.getNodeById(141)?.widgets?.find(w => w.name === 'image');
    }
    function img2imgImageWidget(graph = app.graph) {
      const node = graph?.getNodeById(220);
      return node?.type === 'LoadImageOutput' ? node.widgets?.find(w => w.name === 'image') : null;
    }
    let latestImg2imgResult = null;
    const imgSize = document.createElement('div');
    imgSize.dataset.mossImg2imgSize = '1';
    imgSize.style.cssText = 'display:none;margin-top:6px;color:#d1dfef;line-height:1.45';
    const imgScaleBox = document.createElement('label');
    imgScaleBox.dataset.mossImg2imgScaleBox = '1';
    imgScaleBox.style.cssText = 'display:none;margin-top:6px;color:#d1dfef;line-height:1.45';
    const imgScaleLabel = document.createElement('span');
    imgScaleLabel.textContent = '仅本次图生图缩放底图（不修改原文件）： ';
    const imgScale = document.createElement('select');
    imgScale.dataset.mossImg2imgScale = '1';
    for (const [v, label] of [['1','原尺寸'],['0.75','缩至 75%'],['0.5','缩至 50%']]) {
      const option = document.createElement('option'); option.value = v; option.textContent = label; imgScale.append(option);
    }
    imgScale.value = '1';
    let imgScaleGraph = null;
    let imgScaleBound = null;
    function currentImgScaleSource() {
      const graph = app.graph, node = graph?.getNodeById(220), widget = img2imgImageWidget(graph);
      return {graph, node, widget, value:widget?.value};
    }
    function imgScaleSourceMatches(bound) {
      const current = currentImgScaleSource();
      return !!bound && bound.graph === current.graph && bound.node === current.node &&
        bound.widget === current.widget && bound.value === current.value;
    }
    function resetImgScale(reason) {
      const changed = imgScale.value !== '1';
      imgScale.value = '1'; imgScaleBound = null;
      if (changed && reason) say(reason);
    }
    resetImgScaleChoice = () => {
      resetImgScale('画布已重新加载，缩放已恢复原尺寸；如需缩放请重新选择。');
      imgScaleGraph = app.graph;
    };
    imgScaleBox.append(imgScaleLabel, imgScale);
    // Python's round() uses ties-to-even; ImageScaleBy uses that exact rule.
    function pyRoundPositive(x) {
      const floor = Math.floor(x), fraction = x - floor;
      return fraction === 0.5 ? floor + (floor % 2) : Math.round(x);
    }
    function selectedImg2imgSize() {
      const graph = app.graph, node = graph?.getNodeById(220), widget = img2imgImageWidget(graph);
      return img2imgDisplayedSize(node, widget, globalThis.location?.href || '');
    }
    async function scaledRecordSupported() {
      const abort = new AbortController();
      const timer = setTimeout(() => abort.abort(), 3500);
      try {
        const response = await api.fetchApi('/qwen-local/img2img-record-capabilities',
                                            {cache:'no-store', signal:abort.signal});
        if (!response.ok) return false;
        const caps = await response.json();
        return caps?.version === 1 && caps?.vae_encode_links === true && caps?.image_scale_by_links === true;
      } catch (_) { return false; }
      finally { clearTimeout(timer); }
    }
    function refreshImg2imgSize() {
      const graph = app.graph, node = graph?.getNodeById(220), widget = img2imgImageWidget(graph);
      if (!widget || typeof widget.value !== 'string' || !widget.value.trim()) {
        imgSize.textContent = '图生图底图尺寸：请先选择图片。';
        return;
      }
      const size = img2imgDisplayedSize(node, widget, globalThis.location?.href || '');
      const factor = Number(imgScale.value);
      const resizeText = size && (factor === 0.75 || factor === 0.5)
        ? '；本次缩放后 ' + pyRoundPositive(size.width*factor) + ' × ' + pyRoundPositive(size.height*factor) + ' px'
        : '';
      imgSize.textContent = size
        ? '图生图底图预览尺寸：' + size.width + ' × ' + size.height + ' px' + resizeText + '（编码时可能裁边）'
        : '图生图底图尺寸：预览未就绪或无法核验；请查看节点预览。';
    }
    imgScale.addEventListener('change', () => {
      imgScaleBound = imgScale.value === '1' ? null : currentImgScaleSource();
      refreshImg2imgSize();
    });
    function eligibleImg2imgResult() {
      const item = latestImg2imgResult;
      return !!item && !pending && !capturing && !scaleAdmissionPending && active() && app.graph === item.graph &&
        img2imgImageWidget(item.graph) === item.widget && item.widget.value === item.previous;
    }
    const originalAppQueue = app.queuePrompt;
    app.queuePrompt = function(number, count = 1, options = {}) {
      const targets = Array.isArray(options) ? options : options?.queueNodeIds;
      if (multiActive() && !capturing) {
        say('请使用左下角的“生成底图”或“开始微调”，以正确处理参考图开关。');
        return Promise.resolve(false);
      }
      if (active() && (!Array.isArray(targets) || targets.length === 0)) {
        say('请使用左下角的“生成底图”或“开始微调”，分别运行两个阶段。');
        return Promise.resolve(false);
      }
      return originalAppQueue.call(this, number, count, options);
    };
    function imagePath(image) {
      if (!image || image.type !== 'output' || typeof image.filename !== 'string' ||
          !image.filename || /[\\/\x00]/.test(image.filename) || image.filename === '.' || image.filename === '..') return null;
      const sub = image.subfolder || '';
      if (typeof sub !== 'string' || sub.includes('\\') || sub.startsWith('/') ||
          sub.split('/').some(x => x === '..' || x === '.' || x.includes('\x00'))) return null;
      return (sub ? sub.replace(/\/$/, '') + '/' : '') + image.filename + ' [output]';
    }
    function bind(item, value) {
      if (!active() || app.graph !== item.graph || imageWidget(item.graph) !== item.widget) {
        say('结果已保存；当前画布已切换，请在微调底图节点手动选择它并确认。');
        return;
      }
      if (item.widget.value !== item.previous) {
        say('结果已保存；你在运行期间更换了底图，未覆盖你的选择。请确认当前底图。');
        return;
      }
      const options = item.widget.options?.values;
      if (Array.isArray(options) && !options.includes(value)) options.push(value);
      item.widget.value = value;
      item.widget.callback?.(value);
      item.graph.change?.();
      item.graph.setDirtyCanvas?.(true, true);
      confirmed = {graph:item.graph, value};
      say((item.target === '8' ? '底图已保存并接入：' : '微调结果已接入下一轮：') + value +
          '。修改要求后可点击“开始微调”。');
    }
    function finish(item, succeeded) {
      if (!pending || pending.id !== item.id) return;
      pending = null;
      if (isWaiGraph(item.graph)) void confirmWaiRecord(item);
      if (!succeeded) { say('任务没有成功完成；保留之前选择的底图。'); return; }
      if (item.target === '224') {
        const value = item.images?.length === 1 ? imagePath(item.images[0]) : null;
        if (!value) {
          latestImg2imgResult = null;
          say('MOSS 图生图任务完成，但结果路径无法确认，请到输出目录查看。');
        } else if (!active() || app.graph !== item.graph || img2imgImageWidget(item.graph) !== item.widget ||
                   item.widget.value !== item.previous) {
          latestImg2imgResult = null;
          say('图生图结果已保存；画布或底图已改变，请自行选择结果，不会覆盖当前选择。');
        } else {
          latestImg2imgResult = {graph:item.graph, widget:item.widget, previous:item.previous, value};
          say('MOSS 图生图结果已保存；点击“接回图生图底图”可用于下一轮。');
        }
        return; // Never replace either image automatically.
      }
      if (item.images?.length !== 1) {
        say('结果已保存，但不是单张图片；请在微调底图节点手动选择并确认。'); return;
      }
      const value = imagePath(item.images[0]);
      if (!value) { say('结果路径无法确认，请在微调底图节点手动选择并确认。'); return; }
      bind(item, value);
    }
    function onEvent(kind, data) {
      if (!data?.prompt_id) return;
      if (pending?.id === data.prompt_id) {
        if (kind === 'executed' && String(data.node) === pending.target) pending.images = data.output?.images;
        if (kind === 'success') finish(pending, true);
        if (kind === 'error') finish(pending, false);
      } else if (capturing) {
        const list = early.get(data.prompt_id) || [];
        list.push([kind, data]);
        early.set(data.prompt_id, list);
      }
    }
    api.addEventListener('executed', e => onEvent('executed', e.detail));
    api.addEventListener('execution_success', e => onEvent('success', e.detail));
    api.addEventListener('execution_error', e => onEvent('error', e.detail));
    api.addEventListener('execution_interrupted', e => onEvent('error', e.detail));
    async function run(target) {
      if (!active()) return;
      if (pending || capturing || scaleAdmissionPending) { say('当前任务或缩放检查尚未结束，请等待完成。'); return; }
      const isImg2img = target === '224';
      if (isImg2img && (!isWaiGraph(app.graph) || app.graph.getNodeById(224)?.type !== 'SaveImage' ||
          app.graph.getNodeById(222)?.type !== 'KSampler' || app.graph.getNodeById(225)?.type !== 'CLIPTextEncode' ||
          app.graph.getNodeById(226)?.type !== 'CLIPTextEncode')) {
        say('当前画布没有独立 MOSS 图生图分支，请先保存并重新加载新版工作流。'); return;
      }
      const widget = isImg2img ? img2imgImageWidget() : imageWidget();
      if (!widget) { say(isImg2img ? '找不到 MOSS 图生图底图节点，请重新加载工作流。' : '找不到微调底图节点，请重新打开联合工作流。'); return; }
      if (isImg2img && (typeof widget.value !== 'string' || !widget.value.trim() ||
          widget.value.replace(/ \[(?:input|output|temp)\]$/, '') === 'Qwen_edit_example.png')) {
        say('请先在 MOSS 图生图底图节点选择或上传图片。'); return;
      }
      if (target === '108' && (!confirmed || confirmed.graph !== app.graph || confirmed.value !== widget.value)) {
        say('请先生成底图；如要用下拉框选过的图片，请点击“使用所选底图”。'); return;
      }
      const refs = target === '108' && multiActive() ? [
        {enabled:!!refA.check.checked, id:'142', name:refFilename(142), label:'A'},
        {enabled:!!refB.check.checked, id:'143', name:refFilename(143), label:'B'},
      ] : null;
      if (refs) {
        for (const ref of refs) {
          if (ref.enabled && (typeof ref.name !== 'string' || !ref.name.trim() ||
              ref.name.replace(/ \[(?:input|output|temp)\]$/, '') === 'Qwen_edit_example.png')) {
            say('参考 ' + ref.label + ' 已勾选，请先在对应节点选择或上传自己的图片。'); return;
          }
        }
      }
      const useFix = target === '108' && fixCheck.checked;
      const useStyle = target === '8' && isWaiGraph(app.graph) && app.graph.extra?.wai_scoped_style_version === 1 && styleCheck.checked;
      const scale = isImg2img ? imgScale.value : '1';
      if (isImg2img && !['1', '0.75', '0.5'].includes(scale)) { say('缩放设置无效，请重新选择。'); return; }
      if (isImg2img && scale !== '1') {
        if (!imgScaleSourceMatches(imgScaleBound)) {
          resetImgScale('画布或底图已改变，缩放已恢复原尺寸；如需缩放请重新选择。'); return;
        }
        const dimensions = selectedImg2imgSize();
        if (!dimensions) { say('请先等待所选底图预览加载并显示尺寸，再选择缩放。'); return; }
        const factor = Number(scale);
        if (Math.min(pyRoundPositive(dimensions.width * factor), pyRoundPositive(dimensions.height * factor)) < 64) {
          say('缩放后短边不足 64 像素，请改用原尺寸或更大底图。'); return;
        }
        // New frontend may have been refreshed against an old live server.
        // Never submit scaled output unless its recorder supports both links.
        const bound = imgScaleBound;
        scaleAdmissionPending = true;
        let recordSupported = false;
        try { recordSupported = await scaledRecordSupported(); }
        finally { scaleAdmissionPending = false; }
        if (!recordSupported) {
          say('当前服务的运行记录尚不支持缩放；请先保存画布，等任务结束后重启 MOSS。原尺寸仍可使用。'); return;
        }
        if (!active() || pending || capturing || imgScale.value !== scale || imgScaleBound !== bound || !imgScaleSourceMatches(bound)) {
          resetImgScale('画布、底图或缩放设置已改变；请重新选择后提交。'); return;
        }
      }
      const item = {target, graph:app.graph, widget, previous:widget.value, id:null, images:null, refs, useFix, useStyle, imgScale:scale, scaleBound:imgScaleBound};
      if (isImg2img) latestImg2imgResult = null;
      if (target === '108') setQwenSummary(refs, useFix, multiActive());
      if (isWaiGraph(item.graph)) recordStatus({...item, id:'pending'}, '正在提交…');
      capturing = item;
      early.clear();
      const original = api.queuePrompt;
      const hook = async function(...args) {
        const targets = args[2]?.partialExecutionTargets;
        if (capturing === item && item.target === '224') {
          const output = args[1]?.output;
          const linked = (value, node) => Array.isArray(value) && String(value[0]) === node && value[1] === 0;
          if (!Array.isArray(targets) || targets.length !== 1 || String(targets[0]) !== '224' ||
              app.graph !== item.graph || img2imgImageWidget(item.graph) !== item.widget || item.widget.value !== item.previous ||
              output?.['220']?.class_type !== 'LoadImageOutput' || output?.['220']?.inputs?.image !== item.previous ||
              output?.['221']?.class_type !== 'VAEEncode' || !linked(output?.['221']?.inputs?.pixels, '220') ||
              output?.['222']?.class_type !== 'KSampler' || !linked(output?.['222']?.inputs?.latent_image, '221') ||
              !linked(output?.['222']?.inputs?.positive, '225') || !linked(output?.['222']?.inputs?.negative, '226') ||
              output?.['225']?.class_type !== 'CLIPTextEncode' || output?.['226']?.class_type !== 'CLIPTextEncode' ||
              output?.['223']?.class_type !== 'VAEDecode' || !linked(output?.['223']?.inputs?.samples, '222') ||
              output?.['224']?.class_type !== 'SaveImage' || !linked(output?.['224']?.inputs?.images, '223'))
            throw Error('MOSS 图生图底图或独立提示词接线已变化，请检查画布后重新提交。');
          if (item.imgScale !== '1') {
            if (imgScale.value !== item.imgScale || !imgScaleSourceMatches(item.scaleBound)) {
              resetImgScale('画布、底图或缩放设置已改变；请重新确认后提交。');
              throw Error('画布、底图或缩放设置已改变；请重新确认后提交。');
            }
            const id = 'moss_img2img_scale';
            if (Object.hasOwn(output, id)) throw Error('缩放节点 ID 已被占用，请检查画布。');
            const scale = Number(item.imgScale);
            if (![0.75, 0.5].includes(scale)) throw Error('缩放设置无效，请重新选择。');
            const wrapper = args[1];
            // Only the submitted API graph changes; canvas and input file stay untouched.
            args[1] = {...wrapper, output:{...output,
              '221':{...output['221'], inputs:{...output['221'].inputs, pixels:[id, 0]}},
              [id]:{class_type:'ImageScaleBy', inputs:{image:['220',0], upscale_method:'area', scale_by:scale}}
            }};
          }
        }
        if (capturing === item && item.refs && Array.isArray(targets) &&
            targets.length === 1 && String(targets[0]) === '108') {
          const wrapper = args[1], output = wrapper?.output, edit = output?.['104'];
          if (!edit?.inputs) throw Error('找不到图像编辑条件，请重新打开工作流');
          const expectedA = edit.inputs['images.image_2'];
          const expectedB = edit.inputs['images.image_3'];
          const isLink = (v, id) => Array.isArray(v) && String(v[0]) === id && v[1] === 0;
          if (!isLink(expectedA, '142') || !isLink(expectedB, '143'))
            throw Error('参考图接线已改变，请恢复默认工作流后重试');
          for (const ref of item.refs) {
            if (ref.enabled && output?.[ref.id]?.inputs?.image !== ref.name)
              throw Error('参考 ' + ref.label + ' 已改变，请重新确认后提交');
          }
          const inputs = {...edit.inputs};
          delete inputs['images.image_2'];
          delete inputs['images.image_3'];
          let index = 2;
          if (item.refs[0].enabled) inputs['images.image_' + index++] = expectedA;
          if (item.refs[1].enabled) inputs['images.image_' + index++] = expectedB;
          args[1] = {...wrapper, output:{...output, '104':{...edit, inputs}}};
        }
        if (capturing === item && item.useFix && Array.isArray(targets) &&
            targets.length === 1 && String(targets[0]) === '108') {
          args[1] = applyOptionalFix1(args[1], true);
        }
        if (capturing === item && item.useStyle && Array.isArray(targets) &&
            targets.length === 1 && String(targets[0]) === '8') {
          const {applyScopedWaiStyle} = await import('./workflow_wai_style.js');
          args[1] = applyScopedWaiStyle(args[1], true);
        }
        if (capturing === item && isWaiGraph(item.graph) && (target === '8' || target === '224') &&
            Array.isArray(targets) && targets.length === 1 && String(targets[0]) === target) {
          args[1] = bypassDisabledMossLoras(args[1], target === '8' ? '6' : '222');
        }
        let result;
        try {
          result = await original.apply(this, args);
        } catch (error) {
          if (isWaiGraph(item.graph) && error?.response?.error?.type === 'wai_record_unavailable')
            item.recordSubmissionFailure = '运行记录无法写入，任务未提交。请检查保存位置及权限。';
          if (isWaiGraph(item.graph) && error?.response?.error?.type === 'wai_style_unavailable')
            item.recordSubmissionFailure = '画风权重、接线校验失败或资源不足，任务未提交。';
          throw error;
        }
        if (capturing === item && Array.isArray(targets) && targets.length === 1 && String(targets[0]) === target && result?.prompt_id) {
          item.id = result.prompt_id;
          pending = item;
          // The explicit scale applies to this submission only.
          if (item.target === '224' && item.imgScale !== '1' && imgScale.value === item.imgScale)
            resetImgScale('');
          if (isWaiGraph(item.graph)) {
            recordStates.delete('pending');
            recordStatus(item, '已提交，等待完成…');
          }
          for (const [kind, data] of early.get(item.id) || []) onEvent(kind, data);
        }
        return result;
      };
      api.queuePrompt = hook;
      try {
        say(target === '8' ? '正在提交底图……' : target === '224' ? '正在提交 MOSS 图生图……' : '正在提交微调……');
        const ok = await app.queuePrompt(0, 1, {queueNodeIds:[target]});
        if (!ok || !item.id) {
          if (isWaiGraph(item.graph)) {
            recordStates.delete('pending');
            recordStatus({...item, id:'unsubmitted-'+Date.now()}, '任务未提交，记录状态未确认。');
          }
          say(item.recordSubmissionFailure || (target === '8' && isWaiGraph(item.graph) ? mossSubmissionHint() : '提交未成功。可用内存须达到 8 GiB；可先点击“释放模型内存”，稍等后再试。'));
        }
        else if (pending?.id === item.id) say(item.target === '224' ? 'MOSS 图生图已提交，完成后结果会保存；不会自动替换其他底图。' : '任务已提交' + (item.useFix ? '（微调使用 Fix1）' : '') + '，完成后会自动接入微调底图。');
      } catch (e) {
        if (isWaiGraph(item.graph)) {
          recordStates.delete('pending');
          recordStatus({...item, id:'unsubmitted-'+Date.now()}, '任务未提交，记录状态未确认。');
        }
        say(item.recordSubmissionFailure || (target === '8' && isWaiGraph(item.graph) ? ('提交失败：' + (e?.message || String(e)) + '。' + mossSubmissionHint()) : ('提交失败：' + (e?.message || String(e)) + '。内存不足时可先释放模型内存。')));
      } finally {
        if (api.queuePrompt === hook) api.queuePrompt = original;
        capturing = null;
        early.clear();
      }
    }
    button('① 生成底图', () => run('8'), true).dataset.mossTextRun = '1';
    button('② 开始微调', () => run('108'), true).dataset.qwenEditRun = '1';
    const runImg2imgButton = button('③ MOSS 图生图', () => run('224'), true);
    runImg2imgButton.dataset.mossImg2ImgRun = '1';
    const focusImg2imgButton = button('定位图生图', () => focusStage(225));
    const useImg2imgResult = button('接回图生图底图', () => {
      if (!eligibleImg2imgResult()) {
        say('无法接回：尚无本次结果、任务仍在运行，或画布/底图已改变。请手动选择结果。');
        return;
      }
      const item = latestImg2imgResult, widget = item.widget;
      const options = widget.options?.values;
      const added = Array.isArray(options) && !options.includes(item.value);
      if (added) options.push(item.value);
      try {
        widget.value = item.value;
        widget.callback?.(item.value);
        item.graph.change?.();
        item.graph.setDirtyCanvas?.(true, true);
        latestImg2imgResult = null;
        say('已将本次结果设为下一轮 MOSS 图生图底图，Qwen 底图未改变。');
      } catch (_) {
        widget.value = item.previous;
        if (added) { const i = options.indexOf(item.value); if (i >= 0) options.splice(i, 1); }
        latestImg2imgResult = null;
        say('接回失败，已保留原底图；请在图生图底图节点手动选择。');
      }
    });
    useImg2imgResult.dataset.mossImg2imgReuse = '1';

    button('使用所选底图', () => {
      if (!active()) return;
      const value = imageWidget()?.value;
      if (typeof value !== 'string' || !value.endsWith(' [output]')) {
        say('请先在“微调底图”节点选择输出目录中的图片。'); return;
      }
      confirmed = {graph:app.graph, value};
      say('已使用所选底图：' + value + '。填写微调要求后可开始微调。');
    }).dataset.qwenBaseConfirm = '1';
    button('释放模型内存', async () => {
      if (pending || capturing || scaleAdmissionPending) { say('请先等待当前任务或缩放检查结束，再释放模型内存。'); return; }
      try {
        const state = await api.fetchApi('/prompt', {cache:'no-store'});
        const summary = await state.json();
        if (!state.ok || summary.exec_info?.queue_remaining !== 0) {
          say('当前还有任务或状态不可用，请完成后再释放模型内存。'); return;
        }
        const response = await api.fetchApi('/free', {method:'POST', headers:{'Content-Type':'application/json'},
          body:JSON.stringify({unload_models:true,free_memory:true})});
        if (!response.ok) throw new Error('服务拒绝释放请求');
        releaseRequestedAt = Date.now();
        void refreshMemory();
        say('已请求卸载模型和清理缓存，释放可能需要一段时间；当前底图仍保留。');
      } catch (e) { say('释放请求失败：' + (e?.message || String(e))); }
    });
    const focusText = button('定位文生图', () => focusStage(4));
    const focusEdit = button('定位微调', () => focusStage(104));
    const focusMain = button('定位主图', () => focusStage(141));
    focusText.style.order = '-3';
    focusMain.style.order = '-2';
    focusEdit.style.order = '-1';
    panel.append(status);
    panel.append(refBox);
    panel.append(fixBox);
    panel.append(qwenSummary);
    panel.append(imgSize);
    panel.append(imgScaleBox);
    panel.append(styleBox);
    panel.append(mossBox);
    panel.append(promptHelper);
    panel.append(recordInfo);
    memoryInfo.style.whiteSpace = 'pre-line';
    panel.append(memoryInfo);
    let lastRefGraph = null;
    setInterval(() => {
      const enabled = multiActive();
      recordInfo.style.display = active() && isWaiGraph(app.graph) && !collapsed ? 'block' : 'none';
      refBox.style.display = enabled && !collapsed ? 'block' : 'none';
      const fixAvailable = active() && app.graph.getNodeById(36)?.type === 'LoraLoaderModelOnly' &&
        app.graph.getNodeById(106)?.type === 'KSampler';
      fixBox.style.display = fixAvailable && !collapsed ? 'flex' : 'none';
      styleBox.style.display = active() && isWaiGraph(app.graph) && app.graph.extra?.wai_scoped_style_version === 1 && !collapsed ? 'flex' : 'none';
      const mossActive = active() && app.graph.extra?.moss_qwen_combined_version === 1;
      mossBox.style.display = mossActive && !collapsed ? 'block' : 'none';
      runImg2imgButton.style.display = mossActive ? '' : 'none';
      focusImg2imgButton.style.display = mossActive ? '' : 'none';
      useImg2imgResult.style.display = mossActive ? '' : 'none';
      useImg2imgResult.disabled = !eligibleImg2imgResult();
      imgSize.style.display = mossActive && !collapsed ? 'block' : 'none';
      imgScaleBox.style.display = mossActive && !collapsed ? 'block' : 'none';
      qwenSummary.style.display = mossActive && !collapsed ? 'block' : 'none';
      if (mossActive) {
        if (imgScaleGraph !== app.graph) {
          resetImgScale('画布已变化，缩放已恢复原尺寸；如需缩放请重新选择。');
          imgScaleGraph = app.graph;
        } else if (imgScale.value !== '1' && !imgScaleSourceMatches(imgScaleBound)) {
          resetImgScale('底图已变化，缩放已恢复原尺寸；如需缩放请重新选择。');
        }
        refreshImg2imgSize();
        if (!pending && !capturing) setQwenSummary([
          {enabled:!!refA.check.checked}, {enabled:!!refB.check.checked}
        ], !!fixCheck.checked, enabled);
      } else imgScaleGraph = null;
      if (latestImg2imgResult && (!active() || app.graph !== latestImg2imgResult.graph ||
          img2imgImageWidget(latestImg2imgResult.graph) !== latestImg2imgResult.widget ||
          latestImg2imgResult.widget.value !== latestImg2imgResult.previous)) latestImg2imgResult = null;
      promptHelper.style.display = mossActive && !collapsed ? 'block' : 'none';
      if (mossActive) {
        for (const item of mossControls) {
          const node = app.graph.getNodeById(item.id);
          const value = Number(node?.widgets?.find(w => w.name === 'strength_model')?.value);
          item.check.disabled = !node || !Number.isFinite(value);
          item.check.checked = Number.isFinite(value) && value !== 0;
          item.text.textContent = item.label + '（' + (item.check.disabled ? '节点不可用' : '强度 ' + value) + '）';
        }
      }
      if (enabled && lastRefGraph !== app.graph) {
        // Do not carry a previous canvas's opt-ins to a newly loaded graph.
        refA.check.checked = false;
        refB.check.checked = false;
        lastRefGraph = app.graph;
      } else if (!enabled) {
        lastRefGraph = null;
      }
      if (enabled) updateRefLabels();
    }, 500);
    document.body.append(panel);
    setInterval(() => { panel.style.display = active() ? 'block' : 'none'; }, 500);
    setInterval(() => { void refreshMemory(); }, 3000);
    void refreshMemory();
  },
});
