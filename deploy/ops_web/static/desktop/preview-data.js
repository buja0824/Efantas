/* In-memory provider. No fetch, device access, model calls, or dataset writes. */
(function (root) {
  'use strict';
  const sourceCopy=(key,fallback)=>globalThis.EfantasLocale?.t(key,{},fallback)??fallback;
  const requestPattern=(key,fallback)=>new RegExp((root.EfantasLocale?.searchTerms?.(key,fallback)||[fallback]).join('|'),'i');
  const clone = value => JSON.parse(JSON.stringify(value));
  const cameras = [
    { id: 'sample-cam-1', name: sourceCopy("p2.shell.preview_data.7403e3530c","Road junction"), location: sourceCopy("p2.shell.preview_data.f861a1ae60","Sample area A"), source: 'sample://crosswalk', image: 'assets/crosswalk.svg' },
    { id: 'sample-cam-2', name: sourceCopy("p2.shell.preview_data.5519ff0829","Parking entrance"), location: sourceCopy("p2.shell.preview_data.e63ed3dd2e","Sample area B"), source: 'sample://parking', image: 'assets/parking.svg' },
  ];
  function seedEvents(now) {
    return [
      { id: 'sample-101', cameraId: cameras[0].id, title: sourceCopy("p2.shell.preview_data.1abfb0a455","Pedestrian wearing a white top"), kind: 'person', score: 0.87,
        attributes: [[sourceCopy("p2.shell.preview_data.1c544f6516","Top"), sourceCopy("analysis.value.white","White")], [sourceCopy("p2.shell.preview_data.838e02a10d","Bottom"), sourceCopy("p2.shell.preview_data.f775661176","Dark color")], [sourceCopy("analysis.result.object","Object"), sourceCopy("analysis.value.person","Person")]], request: sourceCopy("p2.shell.preview_data.d0f662c188","Find people wearing white tops"),
        note: sourceCopy("p2.shell.preview_data.86630883e9","A pedestrian in a light-colored top appears beside the crosswalk. Review the scene and attributes together.") },
      { id: 'sample-102', cameraId: cameras[1].id, title: sourceCopy("p2.shell.preview_data.8dde111de0","White SUV passing the entrance"), kind: 'vehicle', score: 0.92,
        attributes: [[sourceCopy("p2.shell.preview_data.361d92aa39","Vehicle color"), sourceCopy("analysis.value.white","White")], [sourceCopy("analysis.attribute.body_type","Vehicle type"), 'SUV'], [sourceCopy("analysis.result.object","Object"), sourceCopy("analysis.value.vehicle","Vehicle")]], request: sourceCopy("p2.shell.preview_data.49d2d3858c","Find white SUVs"),
        note: sourceCopy("p2.shell.preview_data.813020cbf9","A white vehicle is passing the parking entrance. Review the evidence scene to check its type and color.") },
      { id: 'sample-103', cameraId: cameras[0].id, title: sourceCopy("p2.shell.preview_data.e76f9023b6","Pedestrian beside a vehicle"), kind: 'relation', score: 0.81,
        attributes: [[sourceCopy("analysis.result.object","Object"), sourceCopy("p2.shell.preview_data.39e415f516","Person and vehicle")], [sourceCopy("role_steps.fact.relations","Relations"), sourceCopy("p2.shell.preview_data.0936363df9","Beside")], [sourceCopy("p2.shell.preview_data.fb77d92a3c","Assessment"), sourceCopy("installation.check","Check required")]], request: sourceCopy("p2.shell.preview_data.95ace017bb","Find pedestrians beside vehicles"),
        note: sourceCopy("p2.shell.preview_data.3d40cafd9e","A person appears beside a vehicle. A single scene cannot establish the actual distance or how long the relation lasted.") },
    ].map((event, i) => ({ ...event, timestamp: new Date(now - (i + 1) * 180000).toISOString(), sample: true, reviewed: false, queryId: 'sample-history' }));
  }
  function createProvider(options = {}) {
    const scheduler = options.scheduler || root;
    const clock = options.now || Date.now;
    const preferences = options.preferences || { get: (_, fallback) => fallback, set() {} };
    const listeners = new Set();
    const timers = new Set();
    let operation = 0;
    let sequence = 0;
    let disposed = false;
    const reviewed = new Set(preferences.get('reviewed', []));
    const state = { cameras: clone(cameras), events: seedEvents(clock()), task: null, connected: true, scenario: 'normal' };
    state.events.forEach(event => { event.reviewed = reviewed.has(event.id); });
    const snapshot = () => clone(state);
    const emit = () => { if (!disposed) listeners.forEach(listener => listener(snapshot())); };
    const cancel = () => { operation += 1; timers.forEach(timer => scheduler.clearTimeout(timer)); timers.clear(); };
    function later(fn, delay, token) {
      const timer = scheduler.setTimeout(() => { timers.delete(timer); if (!disposed && operation === token) fn(); }, delay);
      timers.add(timer);
    }
    function start(payload, outcome = 'success') {
      if (disposed) throw new Error(sourceCopy("p2.shell.preview_data.95705ee503","The preview has ended."));
      if (!state.connected) throw new Error(sourceCopy("p2.shell.preview_data.ddf752d0a3","Reconnect the sample camera first."));
      const request = String(payload.request || '').trim();
      const camera = state.cameras.find(item => item.id === payload.cameraId);
      if (!request || request.length > 500) throw new Error(sourceCopy("p2.shell.preview_data.1d5d3043a6","Enter a search request between 1 and 500 characters."));
      if (!camera) throw new Error(sourceCopy("p2.shell.preview_data.47940e3e64","Select a camera."));
      const maxPersons = Number(payload.max_persons ?? 5);
      if (!Number.isInteger(maxPersons) || maxPersons < 1 || maxPersons > 10) throw new Error(sourceCopy("p2.shell.preview_data.ae21b08e94","Set the number of people to evaluate between 1 and 10."));
      cancel();
      const token = operation;
      const id = 'sample-query-' + (++sequence);
      state.task = { id, request, cameraId: camera.id, status: 'deploying', stage: sourceCopy("p2.shell.preview_data.d8959c49a9","Preparing request"), startedAt: new Date(clock()).toISOString(), matches: 0,
        // Same request key as /api/search; sample source must never reach that API.
        payload: { request, source: camera.source, max_persons: maxPersons } };
      emit();
      later(() => { state.task.stage = sourceCopy("p2.shell.preview_data.ce2c8e96b7","Checking sample camera"); emit(); }, 600, token);
      later(() => {
        state.task.status = outcome === 'error' ? 'error' : 'running';
        state.task.stage = outcome === 'error' ? sourceCopy("p2.shell.preview_data.2ba85ae48b","Could not start the sample search") : sourceCopy("p2.shell.preview_data.e0bbe6bda5","Finding candidates resembling the conditions");
        emit();
      }, 1300, token);
      if (outcome === 'success') later(() => {
        const vehicle = requestPattern('p2.shell.preview.pattern.vehicle','SUV|vehicle|car|sedan').test(request) && !requestPattern('p2.shell.preview.pattern.person','person|people|pedestrian').test(request);
        const relation = requestPattern('p2.shell.preview.pattern.relation','beside|pedestrian').test(request) && requestPattern('p2.shell.preview.pattern.vehicle_relation','vehicle|car').test(request);
        const source = seedEvents(clock())[vehicle ? 1 : relation ? 2 : 0];
        const event = { ...source, id: 'sample-found-' + id, queryId: id, cameraId: camera.id, timestamp: new Date(clock()).toISOString(),
          request, reviewed: false, note: sourceCopy("p2.shell.preview_data.86cb25173b","This candidate is prepared for a workflow demonstration, not an actual analysis of your input. ") + source.note };
        state.events.unshift(event);
        state.task.matches = 1;
        state.task.stage = sourceCopy("p2.shell.preview_data.6f988d9528","Found one sample candidate");
        emit();
      }, 2600, token);
      return id;
    }
    return {
      snapshot,
      subscribe(listener) { listeners.add(listener); listener(snapshot()); return () => listeners.delete(listener); },
      start,
      stop() { cancel(); if (state.task) { state.task.status = 'stopped'; state.task.stage = sourceCopy("p2.shell.preview_data.143bad53a3","Search ended"); } emit(); },
      markReviewed(id) {
        const event = state.events.find(item => item.id === id);
        if (!event) return;
        event.reviewed = !event.reviewed;
        if (event.reviewed) reviewed.add(id); else reviewed.delete(id);
        preferences.set('reviewed', [...reviewed]); emit();
      },
      setScenario(scenario) {
        if (!['normal', 'success', 'empty', 'error', 'disconnected'].includes(scenario)) throw new Error(sourceCopy("p2.shell.preview_data.7f8c33290b","Unknown sample scenario."));
        cancel(); state.scenario = scenario; state.connected = scenario !== 'disconnected'; state.task = null;
        if (['success', 'empty', 'error'].includes(scenario)) start({ request: sourceCopy("p2.shell.preview_data.d0f662c188","Find people wearing white tops"), cameraId: cameras[0].id }, scenario);
        else emit();
      },
      reconnect() { state.connected = true; state.scenario = 'normal'; emit(); },
      destroy() { cancel(); disposed = true; listeners.clear(); },
    };
  }
  const exported = { createProvider, cameras: clone(cameras) };
  root.EfantasPreview = exported;
  if (typeof module !== 'undefined' && module.exports) module.exports = exported;
})(globalThis);
