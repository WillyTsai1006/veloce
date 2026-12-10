const byId = (id) => document.getElementById(id);
const output = byId("output");
const tabs = byId("tabs");
const modeLabels = {
  recorded: "RECORDED AI ARTIFACT",
  deterministic: "DETERMINISTIC BASELINE",
  live: "LIVE REQUEST",
  hybrid: "HYBRID RECOVERY",
};
const operationName = (name) => name.replaceAll("_", " ");
const round = (x, places = 2) => Number(x).toLocaleString("en-US", { maximumFractionDigits: places });
const scientific = (x) => Number(x).toExponential(2);
const seriesColors = ["#99a1ad", "#a5caff", "#f6c580", "#b9f985", "#e3b3ff", "#ff9696"];
let examples = {};
let hardware;
let report;
let view = "analysis";
let analysisView = "llvm_ir";
let selectedCandidate;
let busy = false;

function node(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
}

function note(text) { return node("p", text, "note"); }
function code(text) { return node("pre", text, "code"); }
function json(data) { return JSON.stringify(data, null, 2); }

function keyValues(entries) {
  const list = node("dl", undefined, "kv");
  for (const [label, value] of entries) list.append(node("dt", label), node("dd", value));
  return list;
}

function table(headers, rows) {
  const wrap = node("div", undefined, "table-wrap");
  const grid = node("table");
  const top = grid.createTHead().insertRow();
  for (const header of headers) top.append(node("th", header));
  const body = grid.createTBody();
  for (const values of rows) {
    const row = body.insertRow();
    for (const value of values) {
      const cell = row.insertCell();
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value;
    }
  }
  wrap.append(grid);
  return wrap;
}

function chips(values) {
  const container = node("div", undefined, "chips");
  for (const value of values) container.append(node("span", value, "chip"));
  return container;
}

function feedback(message, error = false) {
  const el = byId("feedback");
  el.hidden = !message;
  el.textContent = message || "";
  el.classList.toggle("error", error);
}

async function fetchJson(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map(({loc, msg}) => `${loc.at(-1)}: ${msg}`).join("\n")
      : data.detail;
    throw new Error(detail || `HTTP ${response.status}`);
  }
  return data;
}

function lineNumbers() {
  const editor = byId("source");
  byId("numbers").textContent = editor.value.split("\n").map((_, i) => i + 1).join("\n");
  byId("numbers").scrollTop = editor.scrollTop;
}

function loadExample() {
  const example = examples[byId("example").value];
  if (!example) return;
  byId("source").value = example.source;
  for (const [control, value] of Object.entries({
    language: example.contract.language, layout: example.contract.layout, numerical: example.contract.mode,
    atol: example.contract.atol, rtol: example.contract.rtol,
  })) byId(control).value = value;
  byId("language").dispatchEvent(new Event("change"));
  byId("numerical").dispatchEvent(new Event("change"));
  lineNumbers();
}

function analysisPanel() {
  const views = {llvm_ir: "LLVM IR", assembly: "Assembly", features: "Static features", structure: "Structural analysis", structural_ir: "Scalar IR evidence", remarks: "Compiler remarks"};
  const controls = node("div", undefined, "subtabs");
  for (const [id, label] of Object.entries(views)) {
    const button = node("button", label, "secondary");
    button.setAttribute("aria-pressed", id === analysisView);
    button.onclick = () => { analysisView = id; render(); };
    controls.append(button);
  }
  output.append(controls);
  const value = report.analysis[analysisView];
  if (analysisView === "structure" && value) {
    output.append(keyValues([["Basic blocks", Object.keys(value.blocks).length],
      ["Control-flow edges", value.edges.length], ["Dominance back-edge candidates", value.back_edges.length],
      ["Loop-carried values", value.loop_carried.length], ["Pointers tracked", value.pointer_operations.length]]),
      note("Line references point to Scalar IR evidence. Vector-width lines point to normalized optimized IR."));
  }

  if (analysisView === "features") output.append(note("Text heuristics derived from compiler IR. Dependencies and memory patterns are hints."));
  output.append(code(typeof value === "string" ? (value || "Clang emitted no vectorization remark.") : json(value)));
}

function semanticPanel() {
  const semantic = report.semantic_ir;
  output.append(node("p", modeLabels[report.mode], "provenance"),
    node("h3", operationName(semantic.operation)),
    keyValues([
      ["Memory", semantic.memory_pattern],
      ["Dependencies", semantic.dependencies.join(", ") || "None identified"],
      ["Numerical policy", semantic.constraints.mode === "strict" ? "Strict f32 comparison · contraction off" : `Relaxed f32 · atol=${report.contract.atol}, rtol=${report.contract.rtol}`],
      ["Side effects", semantic.side_effects],
      ["Unknowns", semantic.unknowns.join(" ") || "None reported"],
    ]));
  const provenance = report.semantic_provenance;
  if (provenance) {
    output.append(keyValues([
      ["Semantic provenance", provenance.source],
      ["Live inference", provenance.inference],
      ["Evidence checker", provenance.evidence_check],
      ...(provenance.check_detail ? [["Rejected hypothesis", provenance.check_detail]] : []),
      ["Invocation / fallback", provenance.reason || provenance.lift_abstention || "Deterministic trace resolved"],
    ]));
  }
  if (report.recorded_provenance) output.append(note(report.recorded_provenance.method));
  if (semantic.schema_version === "2.0") {
    const c = semantic.computation;
    if (c) {
      const details = node("details");
      details.append(node("summary", "Typed expression and legality"),
        code(json(c)));
      output.append(details);
    } else output.append(note("Semantic IR v2 has no resolved typed computation for this input."));
  }
  if (semantic.hypotheses.length) {
    output.append(table(["Hypothesis", "Self-reported score", "Evidence"], semantic.hypotheses.map(
      (h) => [operationName(h.operation), round(h.confidence), h.evidence.join("; ")])));
  }
  const details = node("details");
  details.append(node("summary", "Schema-validated JSON"), code(json(semantic)));
  output.append(details);
}

function hardwarePanel(profile) {
  if (!profile) return;
  const cpu = profile.cpu;
  const flags = ["avx2", "avx512f", "fma", "asimd"].filter((flag) => cpu.isa.includes(flag));
  output.append(node("h3", cpu.model), chips([profile.architecture, `${cpu.logical_cores} available logical CPUs`, ...flags]),
    keyValues([
      ["Physical cores", cpu.physical_cores], ["Quota-aware cores", cpu.thread_budget],
      ["CPU quota", profile.limits.cpu_max], ["Memory quota", profile.limits.memory_max],
      ["Compiler", profile.compiler.version],
      ["GPU availability", profile.gpu.available === true ? (profile.gpu.model || "Detected") : profile.gpu.available],
      ["Eligible targets", [profile.architecture, ...flags].join(", ")],
    ]),
    table(["Level", "Type", "Size"], cpu.cache.map((c) => [c.level, c.type, c.size])));
  const details = node("details");
  details.append(node("summary", "Full hardware profile"), code(json(profile)));
  output.append(details);
}

function candidatePanel() {
  const candidates = report.candidates;
  if (!candidates.length) {
    output.append(note("Run Optimize to compile and test candidates."));
    return;
  }
  output.append(note(report.selection_reason));
  const contract = report.contract;
  output.append(note(contract.mode === "strict"
    ? "Strict f32 uses bitwise comparison and keeps reduction order. Ordered alternatives are eligible."
    : `Relaxed f32 uses atol=${contract.atol} and rtol=${contract.rtol}. Reordered accumulators must pass these tolerances.`));
  if (report.search) {
    const search = node("details");
    search.append(node("summary", "Bounded search space and decisions"), code(json(report.search)));
    output.append(search);
  }
  if (report.dispatch) {
    const dispatch = report.dispatch;
    output.append(keyValues([["Selection mode", "Adaptive"], ["Active exact-size routes",
      Object.entries(dispatch.routes).map(([n, id]) => `n=${n} → ${id}`).join(", ") || "Compiler for all sizes"],
      ["Fallback", dispatch.fallback || "None"], ["Independent retest sizes", dispatch.holdout_sizes?.join(", ") || "Unavailable"]]));
    if (dispatch.measurements) {
      const evidence = node("details");
      evidence.append(node("summary", "Dispatcher overhead and independent retest"), code(json(dispatch.measurements)));
      output.append(evidence);
    }
  }
  output.append(table(["Candidate", "Provenance", "Status"], candidates.map((c) => {
    const name = node("button", c.id, "secondary");
    name.setAttribute("aria-pressed", c.id === selectedCandidate);
    name.onclick = () => { selectedCandidate = c.id; render(); };
    return [name, c.generation, node("span", c.status, c.status === "ACCEPTED" ? "good" : c.status.endsWith("FAILED") ? "bad" : "")];
  })));
  const candidate = candidates.find((c) => c.id === selectedCandidate) || candidates[0];
  const validation = candidate.validation;
  output.append(node("h3", candidate.strategy),
    keyValues([
      ["Required ISA", candidate.isa.join(", ") || "Compiler-selected"],
      ["Compiler flags", candidate.flags.join(" ")],
      ["Compile time", candidate.compilation_seconds === undefined ? "Unavailable" : `${candidate.compilation_seconds}s`],
      ["Validation", validation ? `${validation.tested - validation.failed_cases}/${validation.tested} cases passed` : "Unavailable"],
      ["Max absolute / relative error", validation ? `${scientific(validation.max_absolute_error)} / ${scientific(validation.max_relative_error)}` : "Unavailable"],
      ["Assumptions", candidate.assumptions.join(", ") || "Original contract"],
      ["Search parameters", Object.entries(candidate.parameters || {}).map(([key,value]) => `${key}=${value}`).join(", ") || "Baseline"],
    ]));
  if (candidate.reason) output.append(note(candidate.reason));
  if (candidate.compile_diagnostics) output.append(code(candidate.compile_diagnostics));
  if (validation?.failures.length) {
    const detail = node("details");
    detail.append(node("summary", "Failed holdout inputs"), code(json(validation.failures)));
    output.append(detail);
  }
  const comparison = node("div", undefined, "compare");
  for (const [title, source] of [["Original", report.original_source], [candidate.id, candidate.source]]) {
    const side = node("div");
    side.append(node("h4", title), code(source));
    comparison.append(side);
  }
  output.append(comparison);
  if (report.refinement.length) {
    const detail = node("details");
    detail.append(node("summary", "Refinement history"), code(json(report.refinement)));
    output.append(detail);
  }
}

function chart(canvas, rows) {
  const width = canvas.clientWidth, height = canvas.clientHeight;
  if (!width) return;
  const scale = devicePixelRatio || 1;
  canvas.width = width * scale;
  canvas.height = height * scale;
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  const sizes = Object.keys(rows[0].benchmark);
  const points = rows.flatMap((c) => Object.values(c.benchmark).map((t) => Math.log10(t.median_ns)));
  const low = Math.floor(Math.min(...points)), high = Math.max(low + 1, Math.ceil(Math.max(...points)));
  const x = (index) => 58 + index * Math.max(30, width - 84) / Math.max(1, sizes.length - 1);
  const y = (value) => (height - 35) - (value - low) * (height - 58) / (high - low);
  ctx.font = "11px monospace";
  for (let i = low; i <= high; i++) {
    ctx.strokeStyle = "#333842";
    ctx.beginPath(); ctx.moveTo(52, y(i)); ctx.lineTo(width - 13, y(i)); ctx.stroke();
    ctx.fillStyle = "#a9b3c1"; ctx.fillText(`10^${i} ns`, 6, y(i) + 4);
  }
  sizes.forEach((n, index) => ctx.fillText(n, x(index) - 8, height - 12));
  rows.forEach((candidate, index) => {
    ctx.strokeStyle = ctx.fillStyle = seriesColors[index % seriesColors.length];
    ctx.lineWidth = 2;
    ctx.beginPath();
    sizes.forEach((n, i) => {
      const value = y(Math.log10(candidate.benchmark[n].median_ns));
      if (i === 0) ctx.moveTo(x(i), value);
      else ctx.lineTo(x(i), value);
    });
    ctx.stroke();
    sizes.forEach((n, i) => {
      ctx.beginPath(); ctx.arc(x(i), y(Math.log10(candidate.benchmark[n].median_ns)), 3.5, 0, 2 * Math.PI); ctx.fill();
    });
  });
}

function engineeringEvidence() {
  if (!report.diagnostics) return;
  const details = node("details");
  details.append(node("summary", "Optimization diagnostics"),
    table(["Evidence level", "Finding", "Basis"], report.diagnostics.map(row =>
      [row.level, row.detail, row.evidence])));
  const cost = node("details");
  cost.append(node("summary", "Optimization cost and break-even calls"),
    note("Online phase times are seconds. Estimates require paired evidence and an accepted implementation."),
    keyValues(Object.entries(report.phase_seconds).map(([name, seconds]) =>
      [operationName(name), seconds == null ? "Unknown" : `${round(seconds, 4)} s`])),
    note(report.cost.reason));
  const sizes = Object.entries(report.cost.sizes);
  if (sizes.length) {
    cost.append(table(["n", "Median saved ns per call", "Estimated calls", "Calls at minimum observed savings"],
      sizes.map(([n, result]) => [n, round(result.median_saved_ns_per_call), result.estimated_calls,
        result.calls_at_minimum_observed_savings])));
  }
  if (report.cost.excluded?.length) cost.append(note(`Excluded costs · ${report.cost.excluded.join(", ")}`));
  output.append(details, cost);
}

function benchmarkPanel() {
  engineeringEvidence();
  const evaluated = report.candidates.filter((c) => c.benchmark);
  if (!evaluated.length) {
    output.append(note("No completed native benchmark for this run."));
    return;
  }
  if (report.benchmark_sessions?.length) {
    const rounds = report.benchmark_sessions.at(-1);
    const details = node("details");
    details.append(node("summary", "Interleaved rounds and paired uncertainty"),
      note(`${rounds.process_rounds} independent rounds per size. Process medians are paired against the fastest optimized compiler in that round. Minimum ratio and cross-round gate are used conservatively.`),
      code(json({pinned_cpu: report.benchmark_affinity_cpu, execution_order: rounds.execution_order,
        paired: Object.fromEntries(evaluated.filter(c=>c.paired).map(c=>[c.id,c.paired]))})));
    output.append(details);
  }
  output.append(node("h3", `Selected: ${report.winner || "none"}`), note(report.selection_reason));
  const canvas = node("canvas");
  canvas.setAttribute("aria-label", "Median kernel latency versus input size on a logarithmic latency axis");
  canvas.setAttribute("role", "img");
  output.append(canvas);
  chart(canvas, evaluated);
  const legend = chips(evaluated.map((c) => c.id));
  Array.from(legend.children).forEach((label, index) => {
    label.style.color = seriesColors[index % seriesColors.length];
  });
  output.append(legend);
  output.append(table(["Candidate", "n", "Median ns", "P95 ns", "Observed ×", "Runs"], evaluated.flatMap((c) =>
    Object.entries(c.benchmark).map(([n, t]) => [
      c.id, n, round(t.median_ns), round(t.p95_ns), c.speedup?.[n] ? round(c.speedup[n]) : "—",
      t.stable ? t.runs_ns.length : `${t.runs_ns.length} · variable`,
    ]))));
  output.append(node("p", "Speedup uses the faster validated -O3 or -O3 -march=native median at each size.", "help"));
}

function render() {
  for (const button of tabs.querySelectorAll("button")) button.setAttribute("aria-pressed", button.dataset.view === view);
  output.replaceChildren();
  if (view === "hardware") hardwarePanel(report?.hardware || hardware);
  else if (!report) {
    const empty = node("div", undefined, "empty");
    empty.append(node("span", "›_", "empty-icon"), node("h3", "Inspect a lowered kernel"),
      node("p", "Analyze to generate compiler output and recover semantics. Optimize to compile, validate, and time candidate kernels."));
    output.append(empty);
  } else {
    ({analysis: analysisPanel, semantic: semanticPanel, candidates: candidatePanel, benchmark: benchmarkPanel})[view]?.();
  }
}

async function run(optimize) {
  if (busy) return;
  busy = true;
  for (const id of ["analyze", "optimize", "research"]) byId(id).disabled = true;
  byId("export").hidden = true;
  byId("run-time").textContent = "Running…";
  feedback(optimize ? "Compiling, validating and benchmarking. This can take several seconds." : "Generating LLVM IR and assembly…");
  try {
    const req = {
      source: byId("source").value,
      contract: {
        language: byId("language").value, layout: byId("layout").value, mode: byId("numerical").value,
        atol: Number(byId("atol").value), rtol: Number(byId("rtol").value),
      },
      mode: byId("mode").value, budget: Number(byId("budget").value), rounds: Number(byId("rounds").value),
      inference_budget: Number(byId("inferences").value), selection: byId("selection").value, timeout: Number(byId("timeout").value),
      negative_control: byId("negative").checked,
    };
    const {job} = await fetchJson(`/api/run?optimize=${optimize}`, {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(req),
    });
    let data;
    do {
      await new Promise((resolve) => setTimeout(resolve, 550));
      data = await fetchJson(`/api/jobs/${job}`);
    } while (data.status === "running");
    if (data.status === "error") throw new Error(`${data.code}\n${data.detail}`);
    report = data.report;
    selectedCandidate = report.winner;
    view = optimize ? "candidates" : "analysis";
    byId("run-time").textContent = `${round(report.total_seconds)} s elapsed`;
    byId("export").href = `/api/jobs/${job}/export`;
    byId("export").hidden = false;
    feedback();
    render();
  } catch (error) {
    byId("run-time").textContent = "Run failed";
    feedback(error.message, true);
  } finally {
    busy = false;
    for (const id of ["analyze", "optimize", "research"]) byId(id).disabled = false;
  }
}

byId("example").onchange = loadExample;
byId("source").oninput = lineNumbers;
byId("source").onscroll = () => { byId("numbers").scrollTop = byId("source").scrollTop; };
byId("source").onkeydown = (event) => {
  if (event.key === "Tab" && !event.shiftKey && !event.ctrlKey) {
    event.preventDefault();
    const editor = event.currentTarget;
    editor.setRangeText("    ", editor.selectionStart, editor.selectionEnd, "end");
    lineNumbers();
  }
  if (event.key === "Escape") byId("analyze").focus();
};
byId("language").onchange = () => { byId("source-lang").textContent = byId("language").value === "c" ? "C17" : "C++20"; };
byId("numerical").onchange = () => { byId("tolerances").hidden = byId("numerical").value !== "relaxed"; };
byId("analyze").onclick = () => run(false);
byId("optimize").onclick = () => run(true);
tabs.onclick = (event) => {
  if (event.target.dataset.view) {
    view = event.target.dataset.view;
    render();
  }
};
byId("research").onclick = async () => {
  try {
    const data = await fetchJson("/api/research");
    output.replaceChildren(node("p", "HISTORICAL EXPERIMENT · " + modeLabels[data.mode], "provenance"),
      node("h3", "Research results"), keyValues([
        ["Kernels", data.kernels], ["Recovered classifications", `${data.recovered_correct}/${data.kernels}`],
        ["Deterministic classifications", `${data.deterministic_correct}/${data.kernels}`],
        ["AI candidates validated", `${data.ai_validated}/${data.ai_candidates}`],
        ["Baseline retained", data.baseline_retained], ["Alternative selected", data.alternative_kernels_selected],
        ["Negative controls rejected", `${data.negative_controls_rejected}/${data.negative_controls}`],
      ]),
      table(["Operation", "Cases", "Recovered", "Deterministic"], Object.entries(data.by_operation)
        .map(([op, counts]) => [operationName(op), counts.total, counts.recovered_correct, counts.deterministic_correct])),
      note("Recorded results come from offline agent analysis and a separate native run on the recorded Cloud host."));
    for (const button of tabs.querySelectorAll("button")) button.setAttribute("aria-pressed", "false");
  } catch (error) { feedback(error.message, true); }
};

try {
  const [definitions, status] = await Promise.all([fetchJson("/api/examples"), fetchJson("/api/status")]);
  examples = definitions;
  hardware = status.hardware;
  for (const [id, example] of Object.entries(examples)) {
    const opt = node("option", `${operationName(example.label)} · ${id.split("-").at(-1)}`);
    opt.value = id;
    byId("example").append(opt);
  }
  byId("example").value = "matrix_multiplication-1";
  byId("provider").textContent = status.live_configured ? (status.live_http_enabled ? "Live provider configured · local only" : "Live provider configured · HTTP disabled") : "Live provider unconfigured";
  loadExample();
} catch (error) { feedback(`Startup failed: ${error.message}`, true); }
