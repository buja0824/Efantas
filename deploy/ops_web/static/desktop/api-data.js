/* Current ops API -> desktop view model. It never exposes a mutation transport. */
(function (root) {
  'use strict';
  // Compatibility snapshots retain their original Korean copy independently of UI
  // language; view renderers use appPresentation IDs. English remains the fallback.
  const sourceCopy=(key,fallback,values={})=>root.EfantasLocale?.tFor?.('ko',key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(token,name)=>Object.hasOwn(values,name)?String(values[name]):token);
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t?.(key,values,fallback)??fallback.replace(/\{([A-Za-z0-9_]+)\}/g,(token,name)=>Object.hasOwn(values,name)?String(values[name]):token);
  const capability = root.EfantasCapability || (typeof module !== 'undefined' && module.exports ? require('./capability.js') : null);
  const feedback = root.EfantasFeedback || (typeof module !== 'undefined' && module.exports ? require('./feedback.js') : null);
  const copy = value => JSON.parse(JSON.stringify(value));
  const object = value => value && typeof value === 'object' && !Array.isArray(value) ? value : {};
  const text = value => typeof value === 'string' || typeof value === 'number' ? String(value) : '';
  const legacyText = key => {
    const value = root.EfantasLegacyKorean?.[key];
    return typeof value === 'string' && value.length > 0 ? value : null;
  };
  function legacyRecovery(raw) {
    const pattern = legacyText('search.recovery_pattern');
    if (!pattern) return false;
    try { return new RegExp(pattern).test(raw); } catch (_) { return false; }
  }
  function legacySearchStage(raw) {
    // These fixed historical rewrites are protocol compatibility data, separate
    // from UI translations. An incomplete rule set must leave server text alone.
    const rules = [
      ['crashed_pattern', 'crashed_replacement', ''],
      ['pending_text', 'pending_replacement'],
      ['restored_text', 'restored_replacement'],
      ['restarted_text', 'restarted_replacement'],
      ['ended_text', 'ended_replacement'],
      ['separator_pattern', 'separator_replacement', 'g'],
    ];
    const replacements = [];
    for (const [source, target, flags] of rules) {
      const pattern = legacyText('search.' + source), replacement = legacyText('search.' + target);
      if (!pattern || !replacement) return raw;
      try { replacements.push([flags === undefined ? pattern : new RegExp(pattern, flags), replacement]); }
      catch (_) { return raw; }
    }
    return replacements.reduce((stage, [pattern, replacement]) => stage.replace(pattern, replacement), raw);
  }
  function timestamp(event) {
    const value = event.timestamp || event.ts;
    if (value == null || value === '') return null;
    const date = new Date(typeof value === 'number' ? value * 1000 : value);
    return Number.isNaN(date.getTime()) ? null : date.toISOString();
  }
  function scoreInfo(event) {
    const kind = event.scoreKind;
    const label = kind === 'detection' ? tr('device_event.score.detection',"Detection confidence") : kind === 'attribute' ? tr('device_event.score.attribute',"Attribute match score") : tr('device_event.score.server',"Server score");
    const value = typeof event.score === 'number' && Number.isFinite(event.score) ? event.score.toFixed(2) : tr('device_event.score.none',"No score");
    const explanation = kind === 'detection' ? tr('device_event.score.detection_note',"Confidence from the model that detected the target. Score meanings may vary by model and domain.")
      : kind === 'attribute' ? tr('device_event.score.attribute_note',"The server's match score for the requested attributes. It is not the probability of a correct answer or the model's overall accuracy.")
      : tr('device_event.score.unknown_note',"The score type was not provided or could not be interpreted. It is not assumed to be detection confidence or an attribute match score.");
    return { label, value, explanation };
  }
  function targetInfo(event) {
    const relation = event.relation;
    const missing=()=>tr('device_event.none',"Not provided");
    const fields = [[tr('device_event.target',"Target type"), event.targetType || missing()]];
    if (relation) fields.push([tr('device_event.relation',"Relation"), relation.type || missing()], [tr('device_event.subject',"Relation subject"), relation.subject || missing()], [tr('device_event.object',"Relation object"), relation.object || missing()]);
    return fields;
  }
  function searchPresentation(search) {
    const raw = text(search?.message), status = text(search?.status);
    const messageCodePresent = Object.hasOwn(object(search),'message_code');
    const messageCode = messageCodePresent && ['runner_crashed_recovering','runner_restart_pending'].includes(search.message_code)
      ? search.message_code : null;
    const recovering = status === 'running' && (messageCodePresent ? messageCode !== null : legacyRecovery(raw));
    // Coded servers own their display text. Only older servers without the
    // field use the historical Korean wording compatibility path.
    const stage = messageCodePresent ? raw : legacySearchStage(raw);
    return {recovering, stage, messageCodePresent, messageCode,
      statusLabel: recovering ? sourceCopy("p2.controls.prompt_flow.c242","Recovering automatically") : ({running:sourceCopy("workbench.state.device.running","Searching"),deploying:sourceCopy("analysis.state.preparing","Preparing"),stopped:sourceCopy("device_operations.stopped","Stopped"),ended:sourceCopy("analysis.session.stopped","Stopped"),error:sourceCopy("device_legacy.execution_failed","Execution failed")})[status] || sourceCopy("workbench.unknown_status","Status unavailable")};
  }
  function deliveryInfo(event) {
    return event.delivery?.replayed ? {label:tr('device_event.replayed',"Delayed alert"), explanation:tr('device_event.replayed_note',"This result was stored on the device while disconnected and sent after reconnection. Detection time may differ from arrival time.")} : null;
  }
  // Producer-owned flags distinguish missing app text from identical raw text.
  // The original snapshot strings remain available to exports and old consumers.
  function eventText(event,field) {
    const p=event.appPresentation;
    if(!p)return event[field];
    if(field==='attributes')return event.attributes.map(([name,value],i)=>[name,p.missingAttributes.includes(i)?tr('device_event.none',"Not provided"):value]);
    if(field==='title')return p.titleSource==='attributes'?eventText(event,'attributes').slice(0,2).map(([name,value])=>name+': '+value).join(' · '):p.titleSource==='fallback'?tr(p.titleKey,event.title):event.title;
    if(field==='note')return p.noteKey?tr(p.noteKey,p.noteFallback??event.note)+(p.appendReport?' · '+p.report:''):event.note;
    if(field==='conditions')return p.negations.map(row=>[row.name,row.target===null?tr('device_event.negated_missing',"Negated condition (target not provided)"):tr('device_event.negated',"not {target}",{target:row.target})]);
    return event[field];
  }
  function normalize(home, state) {
    if (!home || !state || !Array.isArray(state.events) || !home.cams || Array.isArray(home.cams)) throw new Error(sourceCopy("native.local_llm.error.response_format","Check the server response format."));
    const search = state.search ? object(state.search) : null;
    const sample = /^sample(?:\s|$)/.test(text(state.backend)) || home.backend === 'sample';
    const cameras = new Map();
    function camera(id, values = {}) {
      id = text(id) || 'unknown';
      if (!cameras.has(id)) cameras.set(id, { id, name: id === 'unknown' ? sourceCopy("device_legacy.camera_information_unavailable","Camera information unavailable") : id, appNameKey:id==='unknown'?'device_legacy.camera_information_unavailable':null, frameAge: null, source: null });
      Object.assign(cameras.get(id), values);
      return id;
    }
    for (const channel of Array.isArray(search?.channels) ? search.channels : []) {
      if (channel && channel.id != null) camera(channel.id, { source: text(channel.source) });
    }
    for (const [id, item] of Object.entries(home.cams)) {
      const age = object(item).frame_age;
      camera(id, { frameAge: typeof age === 'number' && Number.isFinite(age) && age >= 0 ? age : null });
    }
    // Restored event logs may contain both pending and completed rows for the same id.
    const unique = new Map();
    for (const item of state.events) {
      if (!item || !/^\d{1,20}$/.test(text(item.id))) continue;
      const id = text(item.id), previous = unique.get(id);
      const rank = status => status==='done'?2:['stale','replayed_no_report','error','capped','off'].includes(status)?1:0;
      if (!previous || rank(item.report_status)>rank(previous.report_status)) unique.set(id, item);
    }
    const events = [...unique].map(([id, item]) => {
      const attributes = Object.entries(object(item.attributes)).filter(([key,value])=>key!=='_head_visible'&&!object(value).gate).map(([key, value]) => [key, text(object(value).label) || text(value) || sourceCopy("setup.model.no_info","No information")]);
      const queryId = text(item.query_id);
      const current = Boolean(search?.query_id) && queryId === text(search.query_id);
      const targetType = typeof item.target_type === 'string' ? item.target_type : null;
      const rawRelation = object(item.relation);
      const relation = item.relation ? Object.fromEntries(['type', 'subject', 'object', 'description'].map(k => [k, typeof rawRelation[k] === 'string' ? rawRelation[k] : null])) : null;
      const kind = item.relation ? 'relation' : ['person', 'vehicle'].includes(item.target_type) ? item.target_type : 'candidate';
      const request = text(item.request) || (current ? text(search.request) : '');
      const title = text(item.description) || attributes.slice(0, 2).map(([key, value]) => key + ': ' + value).join(' · ') || (item.relation ? sourceCopy("device_event.relation_candidate","Relation candidate") : sourceCopy("device_event.candidate","Detection candidate"));
      const score = typeof item.score === 'number' && Number.isFinite(item.score) ? item.score : null;
      const status = text(item.report_status);
      const note = (status === 'capped' ? sourceCopy("device_event.note.capped","Higher-level report skipped (hourly limit)")+(text(item.report)?' · '+text(item.report):'') : status === 'off' ? sourceCopy("device_event.note.off","Higher-level reporting off (hourly limit: 0)")+(text(item.report)?' · '+text(item.report):'') : status === 'replayed_no_report' ? sourceCopy("device_event.note.replayed_no_report","Additional LLM reporting was skipped because alerts arrived in a batch after reconnection. Detection records and saved images remain available.") : text(item.report)) || (status === 'stale' ? sourceCopy("device_event.note.stale","This event belongs to an earlier query. Reporting was skipped.") : status === 'pending' ? sourceCopy("device_event.note.pending","The server is preparing a report.") : sourceCopy("device_event.note.missing","The server did not provide scene notes."));
      const attributeRows=Object.entries(object(item.attributes)).filter(([key,value])=>key!=='_head_visible'&&!object(value).gate);
      const appPresentation={titleSource:text(item.description)?'server':attributes.length?'attributes':'fallback',titleKey:item.relation?'device_event.relation_candidate':'device_event.candidate',
        missingAttributes:attributeRows.flatMap(([,value],i)=>text(object(value).label)||text(value)?[]:[i]),
        noteKey:['capped','off','replayed_no_report'].includes(status)?'device_event.note.'+status:text(item.report)?null:'device_event.note.'+(['stale','pending'].includes(status)?status:'missing'),
        noteFallback:status==='capped'?sourceCopy("device_event.note.capped","Higher-level report skipped (hourly limit)"):status==='off'?sourceCopy("device_event.note.off","Higher-level reporting off (hourly limit: 0)"):note,
        appendReport:['capped','off'].includes(status)&&!!text(item.report),report:['capped','off'].includes(status)?text(item.report):'',
        negations:attributeRows.filter(([,v])=>object(v).negate===true).map(([name,v])=>({name,target:typeof v.target==='string'?v.target:null}))};
      const scoreKind = typeof item.score_kind === 'string' ? item.score_kind : null;
      const stages=Array.isArray(item.chain)?item.chain.filter(c=>c&&typeof c.stage==='string').map(c=>({name:c.stage,matched:typeof c.matched==='boolean'?c.matched:null,score:typeof c.score==='number'&&Number.isFinite(c.score)?c.score:null})):[];
      return { id, eventUid:text(item.event_uid), delivery:{replayed:object(item.delivery).replayed === true, queuedAt:timestamp({timestamp:object(item.delivery).queued_at}), receivedAt:timestamp({timestamp:object(item.delivery).received_at})}, cameraId: camera(item.camera ?? item.camera_id), queryId, runId:text(item.run_id), runIdSource:text(item.run_id_source), stages, request, title, kind, targetType, relation, attributes, score, scoreKind, note,appPresentation,
        gates: object(item.gates), unjudged: Array.isArray(item.unjudged)?item.unjudged:[],
        conditions: Object.entries(object(item.attributes)).filter(([key,v])=>key!=='_head_visible'&&!object(v).gate&&object(v).negate===true).map(([key,v])=>[key,typeof v.target==='string'?v.target+sourceCopy("device_legacy.is_not"," is not"):sourceCopy("device_event.negated_missing","Negated condition (target not provided)")]),
        tracks: (Array.isArray(object(item.origin).tracks)?item.origin.tracks:[]).filter(v=>typeof v==='string'||Number.isSafeInteger(v)).map(String).slice(0,30), trackScope: text(item.run_id)||text(object(item.origin).session)||queryId, receivedAt: timestamp({timestamp:item.received_at||object(item.delivery).received_at}),
        feedback: feedback.normalize(item), timestamp: timestamp(item), reportStatus: status, sample: sample || item.sample === true, reviewed: false,
        hasThumbnail: item.thumb_url === '/api/events/' + id + '/thumb.jpg', image: null, imageStatus: 'idle' };
    }).sort((a, b) => (b.timestamp || '').localeCompare(a.timestamp || '') || (BigInt(a.id) < BigInt(b.id) ? 1 : BigInt(a.id) > BigInt(b.id) ? -1 : 0));
    const task = search ? {
      runId: text(search.run_id),
      id: text(search.query_id), request: text(search.request) || text(search.description) || sourceCopy("device_event.request_missing","Request not provided"),appRequestMissing:!text(search.request)&&!text(search.description),
      status: ['deploying', 'running', 'stopped', 'ended', 'error'].includes(search.status) ? search.status : 'unknown',
      ...searchPresentation(search), startedAt: timestamp({ timestamp: search.deployed_at }),
      capability: capability.fromSearch(search),
      cameraIds: (Array.isArray(search.channels) ? search.channels : []).filter(Boolean).map(item => text(item.id)).filter(Boolean),
      // This is the number in the server's retained event list, not a lifetime total.
      matches: search.query_id ? events.filter(event => event.queryId === text(search.query_id)).length : 0,
    } : null;
    const device = object(home.device);
    return { cameras: [...cameras.values()], events, task, sample,
      deviceObservation: { age: typeof home.device_age === 'number' && Number.isFinite(home.device_age) && home.device_age >= 0 ? home.device_age : null,
        runner: device.runner===true?'runner':device.runner===false||device.runner===null?'':typeof device.runner==='string'?device.runner:null, sllm: typeof device.sllm === 'boolean' ? device.sllm : null },
      searchGeneration: Number.isSafeInteger(state.search_generation) ? state.search_generation : null };
  }
  function createProvider({ bridge, preferences, origin }) {
    let disposed = false;
    const listeners = new Set(), images = new Map();
    const key = 'api-reviewed:' + origin;
    const saved = preferences.get(key, []);
    const reviewed = new Set(Array.isArray(saved) ? saved : []);
    let state = { mode: 'api', readonly: true, connected: false, connection: 'loading', stream: 'connecting',
      connectionReason:null, connectionObservedAt:null, lastUpdated: null, cameras: [], events: [], task: null, sample: false };
    const emit = () => { if (!disposed) listeners.forEach(fn => fn(copy(state))); };
    function receive(message) {
      if (disposed) return;
      try {
        const packet = JSON.parse(message), next = normalize(packet.home, packet.state);
        next.events.forEach(event => {
          event.reviewed = reviewed.has(event.id);
          const image = images.get(event.id);
          if (image) Object.assign(event, image);
        });
        const ids = new Set(next.events.map(event => event.id));
        for (const id of images.keys()) if (!ids.has(id)) images.delete(id);
        state = { ...state, ...next, connected: true, connection: 'ready', lastUpdated: packet.receivedAt };
      } catch (_) {
        state.connected = false; state.connection = 'invalid';
      }
      emit();
    }
    function connection(message) {
      if (disposed) return;
      try {
        const info = JSON.parse(message);
        if (info.status !== 'ready' || state.connection !== 'invalid') {
          state.connected = info.status === 'ready'; state.connection = info.status;
        }
        state.connectionReason=typeof info.reason==='string'?info.reason:null;
        state.connectionObservedAt=typeof info.observedAt==='string'?info.observedAt:null;
        state.stream = info.stream; emit();
      } catch (_) { /* A malformed status cannot erase the last snapshot. */ }
    }
    function thumbnail(id, image) {
      if (disposed) return;
      const event = state.events.find(item => item.id === id);
      if (!event) return;
      const valid = typeof image === 'string' && /^data:image\/jpeg;base64,[A-Za-z0-9+/=]+$/.test(image);
      const value = { image: valid ? image : null, imageStatus: valid ? 'ready' : 'missing' };
      images.set(id, value); Object.assign(event, value); emit();
    }
    function thumbnailStatus(id, packet) {
      if(disposed)return;
      const event=state.events.find(item=>item.id===id),previous=images.get(id);
      if(!event||!previous)return;
      try {
        const status=typeof packet==='string'?JSON.parse(packet):packet;
        if(!status||typeof status!=='object')return;
        const value={...previous};
        if(status.state==='blocked'&&status.code==='face_safe_unavailable'){
          value.image=null;value.imageStatus='blocked';value.imageError={code:status.code,reason:['models_missing','anonymized_copy_missing','processing_failed'].includes(status.reason)?status.reason:'unknown'};
        }else if(status.state==='ready'&&previous.image){
          const meta=status.face_blur;
          value.imageBlur=meta&&['all','partial','none'].includes(meta.blur)&&['app_identity','app_general','out_identity','out_general','strict','unknown_run'].includes(meta.rule)?{blur:meta.blur,rule:meta.rule}:{blur:'unknown'};
        }
        images.set(id,value);Object.assign(event,value);emit();
      }catch(_){/* Diagnostics cannot create an image or clear a refusal. */}
    }
    function invalidateThumbnails(){
      if(disposed)return;images.clear();
      for(const event of state.events){event.image=null;event.imageStatus='idle';delete event.imageError;delete event.imageBlur;}
      emit();
    }
    bridge.snapshotReady.connect(receive);
    bridge.connectionChanged.connect(connection);
    bridge.thumbnailReady.connect(thumbnail);
    bridge.thumbnailStatusReady?.connect?.(thumbnailStatus);
    bridge.thumbnailCacheInvalidated?.connect?.(invalidateThumbnails);
    return {
      snapshot: () => copy(state),
      subscribe(fn) { listeners.add(fn); fn(copy(state)); return () => listeners.delete(fn); },
      start() { throw new Error(sourceCopy("p2.analysis.api_data.46b1459e0052","The current connection is read-only.")); },
      stop() { throw new Error(sourceCopy("p2.analysis.api_data.46b1459e0052","The current connection is read-only.")); },
      connect() { bridge.start(); },
      refresh() {
        for (const [id, image] of images) if (['missing','blocked'].includes(image.imageStatus)) {
          images.delete(id);
          const event = state.events.find(item => item.id === id);
          if (event) { event.imageStatus = 'idle'; event.image = null; delete event.imageError; delete event.imageBlur; }
        }
        bridge.refresh(); emit();
      },
      loadThumbnail(id) {
        const event = state.events.find(item => item.id === id);
        if (!event?.hasThumbnail || images.has(id) || !state.connected || disposed) return;
        images.set(id, { image: null, imageStatus: 'loading' });
        event.imageStatus = 'loading'; bridge.readThumbnail(id);
      },
      markReviewed(id) {
        const event = state.events.find(item => item.id === id);
        if (!event) return;
        event.reviewed = !event.reviewed;
        if (event.reviewed) reviewed.add(id); else reviewed.delete(id);
        preferences.set(key, [...reviewed]); emit();
      },
      destroy() {
        disposed = true; listeners.clear();
        bridge.snapshotReady.disconnect(receive); bridge.connectionChanged.disconnect(connection); bridge.thumbnailReady.disconnect(thumbnail);
        bridge.thumbnailStatusReady?.disconnect?.(thumbnailStatus);bridge.thumbnailCacheInvalidated?.disconnect?.(invalidateThumbnails);
        bridge.stop();
      },
    };
  }
  const api = { normalize, createProvider, scoreInfo, targetInfo, searchPresentation, deliveryInfo, eventText };
  root.EfantasApi = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(globalThis);
