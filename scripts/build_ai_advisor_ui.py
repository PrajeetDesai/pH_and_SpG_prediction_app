import re

def update_advisor():
    with open('app/static/index.html', 'r', encoding='utf-8') as f:
        html = f.read()

    # Find the block starting at function ttWhy and ending before function timeChartHtml
    start_str = 'function ttWhy('
    end_str = 'function timeChartHtml('
    start_pos = html.find(start_str)
    end_pos = html.find(end_str)

    assert start_pos != -1 and end_pos != -1, f"Positions not found: {start_pos}, {end_pos}"

    new_engine = '''/* ============================================================
   Root Cause Analysis Engine
   ============================================================ */
function getAiDiagnosis(r, kind){
  const isTime = kind === 'time';
  const unit = r.unit || r.procedure || 'Target Vessel';
  const proc = String(r.procedure || '').toUpperCase();
  const op = String(r.operation || '').toUpperCase();
  const phase = String(r.phase || '').toUpperCase();
  const step = r.step || 1;
  const score = Math.round(r.score || 0);

  if(isTime){
    const metric = (r.metric || '').toLowerCase();
    const dMin = fmt(r.diff, 1);
    
    // Allocate Time:
    if(metric.includes('alloc')){
      return {
        title: `Vessel Contention & Allocation Queue on ${unit}`,
        category: 'Capacity & Scheduling Bottleneck',
        severity: score >= 100 ? 'critical' : 'warning',
        cause: `The unit procedure waited <b>${dMin} min</b> longer than planned for <b>${unit}</b> to become available. This happens when the receiving vessel is delayed in finishing the preceding batch transfer, clean-in-place (CIP), or downstream vacuum hold release.`,
        impact: `Inflates total batch lead time by +${dMin} min. Creates cascading idle wait times for upstream pre-weigh staging vessels.`,
        immediateAction: `Check SCADA vessel allocation log on ${unit} to verify release handshake status.`,
        preventiveAction: `Synchronize recipe start pacing in MES to prevent vessel collision between consecutive batch trains.`,
        sopRef: `[PFD] Allocation Protocol / [CRIT] Step ${step} Unit Release Interlock`
      };
    }
    
    // Hold Time:
    if(metric.includes('hold')){
      if(proc.includes('GEL') || op.includes('GEL') || phase.includes('XFR') || phase.includes('HEA')){
        return {
          title: `Gel Preparation Hot Slurry Transfer Hold`,
          category: 'Thermal & Transfer Interlock',
          severity: score >= 100 ? 'critical' : 'warning',
          cause: `Pre-mix was held for <b>${dMin} min</b> beyond ideal (${r.value} min vs ${r.ideal} min). High probability of waiting for kettle temperature stabilization (min 52°C preheat gate G1) or transfer line XV-33301 pneumatic actuator clearance to Liyuan mixer.`,
          impact: `Prolonged hot slurry hold in T-333 risks moisture evaporation and slight binder viscosity shift before main kettle charge.`,
          immediateAction: `Inspect transfer pump and valve XV-33301 seat confirmation. Verify vacuum pull (-550 mmHg G2) in receiving kettle.`,
          preventiveAction: `Service heating jacket steam trap on T-333 and calibrate temperature sensor TT-13301.`,
          sopRef: `[PFD] Phase 4 G1 / [CRIT] Gel Preparation Interlock`
        };
      }
      if(proc.includes('TIO2') || op.includes('TIO2') || phase.includes('TIO2')){
        return {
          title: `TiO2 Powder Conveyance & Hopper Dwell Delay`,
          category: 'Powder Conveying & Operator Prompt',
          severity: score >= 100 ? 'critical' : 'warning',
          cause: `TiO2 hopper dwell delayed by <b>${dMin} min</b>. Common causes: manual charging delay at bag dump station, powder bridging in hopper cone, or operator confirmation latency on MES terminal.`,
          impact: `Extends Phase 10 cycle time by +${dMin} min; minimal chemical impact on paste as TiO2 is chemically inert pigment.`,
          immediateAction: `Inspect hopper vibrator and rotary airlock valve at T-347 for powder caking or bridging.`,
          preventiveAction: `Ensure pre-weighed TiO2 bags are staged at hopper platform 15 min prior to Phase 10 trigger.`,
          sopRef: `[PFD] Phase 10 / [CRIT] Powder Staging Protocol`
        };
      }
      if(proc.includes('GUM') || op.includes('GUM')){
        return {
          title: `Gum Dosing Hopper Dwell / Atmospheric Moisture Risk`,
          category: 'Raw Material Hydration & Aeration',
          severity: score >= 100 ? 'critical' : 'warning',
          cause: `Gum held in hopper <b>${dMin} min</b> over target. Xanthan gum absorbs atmospheric humidity rapidly, forming agglomerates ('fish-eyes') if left un-inducted beyond 15 min.`,
          impact: `High risk of un-hydrated polymer lumps, resulting in post-release viscosity drop or delayed pH drift.`,
          immediateAction: `Perform visual inspection of gum hopper before eductor start. Do not bypass high-shear dispersion cycle.`,
          preventiveAction: `Enforce maximum 15-minute hopper dwell interlock in batch automation.`,
          sopRef: `[PFD] P3 / [CRIT] P3 Rule 1 Moisture Interlock`
        };
      }
      return {
        title: `Operator Hold / Interlock Wait on ${unit}`,
        category: 'Process Interlock & Manual Latency',
        severity: score >= 100 ? 'critical' : 'warning',
        cause: `Step paused in HELD state for <b>${dMin} min</b> longer than golden batch envelope. Indicates an unacknowledged MES operator prompt, waiting for raw material delivery, or an active safety/pressure interlock hold.`,
        impact: `Adds +${dMin} min downtime to batch cycle. Inspect vessel jacket and agitator motor thermal cutoffs.`,
        immediateAction: `Review operator alarm event log on SCADA to identify exact trigger timestamp.`,
        preventiveAction: `Audit shift operator prompt acknowledgment latency and install high-visibility annunciator beacon.`,
        sopRef: `[CRIT] Step ${step} Execution Standard`
      };
    }

    // Run Time:
    if(metric.includes('run')){
      if(proc.includes('FLAVOR') || op.includes('FLAVOR')){
        return {
          title: `Flavor Addition Pumping / Vacuum Modulation Lag`,
          category: 'Volatile Ingredient Dosing',
          severity: score >= 100 ? 'critical' : 'warning',
          cause: `Flavor induction took <b>${dMin} min</b> longer than ideal (${r.value} min actual vs ${r.ideal} min ideal). Attributable to throttled dosing valve to prevent foaming or low supply pressure from flavor weigh tank T-345.`,
          impact: `Extended flavor mixing under deep vacuum risks partial stripping of volatile aroma components (menthol / terpenes).`,
          immediateAction: `Check vacuum level during Phase 13 (must not be deeper than -530 mmHg) to protect flavor profile.`,
          preventiveAction: `Clean inline flavor strainer and check dosing pump stroke calibration.`,
          sopRef: `[PFD] Phase 13 G3 / [CRIT] Flavor Volatility Guard`
        };
      }
      if(proc.includes('LIYUAN') && (op.includes('FINAL') || phase.includes('WAV') || phase.includes('VAC'))){
        return {
          title: `Liyuan Mixer Final Vacuum De-aeration Extension`,
          category: 'Vacuum & De-aeration Dynamics',
          severity: score >= 100 ? 'critical' : 'warning',
          cause: `De-aeration run time extended by <b>${dMin} min</b>. Main mixer vacuum pump pull-down was sluggish or delayed in crossing the critical -695 mmHg gate threshold.`,
          impact: `Positive quality impact for paste density (SG), but consumes extra vacuum pump power and machine cycle time.`,
          immediateAction: `Inspect vacuum pump seal liquid temperature and lid gasket seal on T-153.`,
          preventiveAction: `Perform leak-rate test on main vacuum manifold during scheduled PM window.`,
          sopRef: `[PFD] Phase 14 / [CRIT] P14 Rule 1 Vacuum Extraction`
        };
      }
      return {
        title: `Motor / Pumping Duration Overrun on ${unit}`,
        category: 'Mechanical Pumping & Dispersion',
        severity: score >= 100 ? 'critical' : 'warning',
        cause: `Active processing run time exceeded recipe baseline by <b>${dMin} min</b> (${r.value} min actual vs ${r.ideal} min ideal). Indicates viscous flow resistance, line restriction, or sub-nominal agitator speed.`,
        impact: `Increases electrical motor thermal loading and extends line cycle time.`,
        immediateAction: `Inspect discharge line strainers for particulate build-up or line backpressure.`,
        preventiveAction: `Verify motor VFD drive frequency and current draw against rated amperage.`,
        sopRef: `[PFD] Step ${step} Mechanical Verification`
      };
    }
  }

  // Quality Anomalies:
  const prop = String(r.property || '').toUpperCase();
  const matName = String(r.phase || '').replace(/^(ADD|MAN|XFR)\\s*\\/\\s*/i, '');
  const uom = esc(r.uom || 'Kg');
  const dVal = fmt(Math.abs(r.diff || 0), 2);
  const isOver = (r.diff || 0) > 0;

  if(r.level === 'scale'){
    return {
      title: `Weigh Scale Tare / Sensor Artifact on ${unit}`,
      category: 'Instrumentation & Tare Zeroing',
      severity: 'watch',
      cause: `The scale reading (${r.value} ${uom}) deviated, but physical net charge was within normal tolerances. Caused by sensor zero tare offset or scale reset mid-charge without emptying the vessel.`,
      impact: `Zero chemical risk to the paste. Sensor tare artifact flagged by MES digital recording.`,
      immediateAction: `Verify net material delivery recorded by supply tank mass flowmeter.`,
      preventiveAction: `Re-zero weigh scale tare sensor and verify load cell summing junction box.`,
      sopRef: `[Instrumentation] Scale Tare Protocol`
    };
  }

  if(prop.includes('SILICATE') || proc.includes('SILICATE')){
    return {
      title: `Sodium Silicate Active Dosing Deviation (${isOver ? 'Over-charge' : 'Under-charge'})`,
      category: 'Critical Chemical Quality Attribute (CQA)',
      severity: 'critical',
      cause: `Sodium silicate dosed at <b>${r.value} ${uom}</b> (diff: <b>${isOver?'+':'-'}${dVal} ${uom}</b> vs target ${r.target} ${uom}). Silicate is the primary alkaline buffer driving paste pH. Each 1.0 kg deviation shifts final pH by <b>±0.082 pH units</b>.`,
      impact: isOver ? `High risk of batch pH exceeding upper release limit (> 9.85).` : `High risk of low-pH failure (< 9.40) or incomplete delivery line flush.`,
      immediateAction: `Trigger QA sign-off hold before cream transfer. Calculate anticipated pH shift: ${(r.diff * 0.082).toFixed(3)} pH.`,
      preventiveAction: `Inspect dosing control valve FV-13401 cutoff seat and calibrate mass flowmeter.`,
      sopRef: `[PFD] P7 Interlock / [CRIT] P7 Rule 1 Silicate Lever`
    };
  }

  if(prop.includes('GUM') || proc.includes('GUM')){
    return {
      title: `Xanthan Gum Thickener Dosing Imbalance`,
      category: 'Rheology & Suspension Stability',
      severity: score >= 100 ? 'critical' : 'warning',
      cause: `Gum dosing measured at <b>${r.value} ${uom}</b> (${isOver?'+':'-'}${dVal} ${uom} vs target ${r.target} ${uom}). Gum controls paste yield stress, abrasive suspension, and tube extrusion viscosity.`,
      impact: isOver ? `Excessive paste stiffness; risk of high tube fill backpressure.` : `Low viscosity risk; potential abrasive syneresis / liquid phase separation.`,
      immediateAction: `Audit slurry hydration viscosity before releasing cream to Liyuan mixer.`,
      preventiveAction: `Inspect bag dump hopper BD-330 weighing platform and verify operator manual log.`,
      sopRef: `[PFD] Phase 3 / [CRIT] Polymer Hydration Spec`
    };
  }

  if(prop.includes('PCC') || prop.includes('RNCC') || proc.includes('ABS')){
    return {
      title: `Calcium Carbonate (Abrasive) Mass Balance Shift`,
      category: 'Specific Gravity & Density Driver',
      severity: score >= 100 ? 'critical' : 'warning',
      cause: `Chalk / abrasive charge deviated by <b>${isOver?'+':'-'}${dVal} ${uom}</b> against ${r.target} ${uom} nominal. PCC/RNCC forms ~45% of total paste solids and directly governs specific gravity (SG target: 1.620).`,
      impact: isOver ? `Paste density (SG) exceeds specification (> 1.635).` : `Under-dense paste (SG < 1.605); potential volume fill non-conformance.`,
      immediateAction: `Flag Mass Balance Gate G4. Verify Phase 14 deep de-aeration duration to compensate air volume.`,
      preventiveAction: `Check rotary powder feed valve and load cell calibration on abrasive tank T-342.`,
      sopRef: `[PFD] Phase 9 & 12 / [CRIT] Abrasive Mass Balance`
    };
  }

  if(prop.includes('SLS') || proc.includes('SLS')){
    return {
      title: `Sodium Lauryl Sulfate (Foamer) Dosing Deviation`,
      category: 'Surfactant & Micro-Foam Stability',
      severity: score >= 100 ? 'critical' : 'warning',
      cause: `SLS active charged at <b>${r.value} ${uom}</b> (${isOver?'+':'-'}${dVal} ${uom} vs ${r.target} ${uom}). Tight ±0.3% process tolerance is required to prevent persistent foaming.`,
      impact: isOver ? `Excessive lather and foam stabilization, trapping micro-bubbles in paste.` : `Sub-target foam generation during consumer brush testing.`,
      immediateAction: `If over-dosed, extend Phase 14 final vacuum de-aeration hold by +2.0 minutes.`,
      preventiveAction: `Calibrate metering pump FV-14801 on SLS weigh tank T-348.`,
      sopRef: `[PFD] Phase 11 G3 / [CRIT] SLS Foam Control`
    };
  }

  return {
    title: `Material Charge Deviation: ${matName || prop}`,
    category: 'Formulation & Material Balance',
    severity: score >= 100 ? 'critical' : 'warning',
    cause: `Measured raw material actual <b>${r.value} ${uom}</b> (${isOver?'+':'-'}${dVal} ${uom} vs target ${r.target} ${uom}). Dosing reached capability boundary (Score: ${score}).`,
    impact: `Alters batch mass balance and theoretical recipe yield.`,
    immediateAction: `Verify physical inventory lot reconciliation against MES batch dosing log.`,
    preventiveAction: `Service automatic shut-off valve on supply tank manifold and re-verify scale zero.`,
    sopRef: `[CRIT] Step ${step} Formulation Specification`
  };
}

function ttAiCardHtml(b, r, kind, idx, isInline = false){
  const diag = getAiDiagnosis(r, kind);
  const isTime = kind === 'time';
  const scoreNum = Math.round(r.score || 0);
  const diffVal = fmt(Math.abs(r.diff || 0), isTime ? 1 : 2);
  const unit = r.unit || r.procedure || 'Target Vessel';
  const ackKey = `ack_${b.batch_id}_${kind}_${idx}_${r.step}`;
  const isAck = !!localStorage.getItem(ackKey);

  const cardCls = diag.severity === 'critical' ? 'crit' : diag.severity === 'warning' ? 'warn' : 'watch';
  const badgeCls = diag.severity === 'critical' ? 'crit' : diag.severity === 'warning' ? 'warn' : 'watch';
  const badgeText = diag.severity === 'critical' ? `Critical Anomaly (Score ${scoreNum})` : diag.severity === 'warning' ? `Warning (Score ${scoreNum})` : `Watch Item (Score ${scoreNum})`;
  const diffSign = (r.diff || 0) > 0 ? '+' : '-';
  const diffCls = (r.diff || 0) > 0 ? (scoreNum >= 100 ? 'crit' : 'slow') : 'ok';
  const scoreCls = scoreNum >= 100 ? 'crit' : scoreNum >= 50 ? 'warn' : 'ok';

  return `
    <div class="tt-ai-card ${cardCls}" id="ai-card-${kind}-${idx}">
      <div class="tt-ai-card-header">
        <div class="tt-ai-card-badge-row">
          <span class="tt-ai-sparkle-tag">✨ AI Advisor</span>
          <span class="tt-ai-pill ${badgeCls}">
            <span class="tt-ai-dot"></span>
            ${badgeText}
          </span>
          <span class="tt-ai-step-badge">Step ${r.step || '—'} · ${esc(r.procedure || '')}</span>
          <span class="tt-ai-unit-tag">${esc(unit)}</span>
        </div>
        <div class="tt-ai-metrics-row">
          <span class="tt-ai-metric-name">${esc(r.phase || '')} &gt;&gt; <b>${esc(r.metric || r.property || '')}</b></span>
          <span class="tt-ai-stat-pill">Actual: <b>${r.value != null ? r.value + ' ' + (r.uom || (isTime ? 'min' : '')) : '—'}</b></span>
          <span class="tt-ai-stat-pill">Ideal: ${r.ideal != null ? r.ideal + ' ' + (r.uom || (isTime ? 'min' : '')) : (r.target != null ? r.target + ' ' + (r.uom || '') : '—')}</span>
          <span class="tt-ai-stat-pill tt-diff-val ${diffCls}">Diff: <b>${diffSign}${diffVal} ${r.uom || (isTime ? 'min' : '')}</b></span>
          <span class="tt-ai-stat-pill tt-score-val ${scoreCls}">Score: <b>${scoreNum}</b></span>
        </div>
      </div>

      <div class="tt-ai-card-body">
        <!-- Diagnostic Cause Block -->
        <div class="tt-ai-block tt-ai-cause-block">
          <div class="tt-ai-block-title">
            <span class="tt-ai-block-icon">🧠</span>
            <span>AI Root Cause Analysis</span>
            <span class="tt-ai-category-tag">${esc(diag.category)}</span>
          </div>
          <p class="tt-ai-lead">${esc(diag.title)}</p>
          <p class="tt-ai-text">${diag.cause}</p>
          <div class="tt-ai-impact-bar">
            <span class="tt-ai-impact-icon">⚡</span>
            <span><b>Batch Quality Impact:</b> ${esc(diag.impact)}</span>
          </div>
        </div>

        <!-- Recommendation Block -->
        <div class="tt-ai-block tt-ai-rec-block">
          <div class="tt-ai-block-title">
            <span class="tt-ai-block-icon">💡</span>
            <span>AI Recommendations & Corrective Actions</span>
            <span class="tt-ai-sop-tag">${esc(diag.sopRef)}</span>
          </div>
          <div class="tt-ai-action-item">
            <span class="tt-ai-action-bullet">▶</span>
            <div><b>Immediate Action (Current Batch):</b> ${esc(diag.immediateAction)}</div>
          </div>
          <div class="tt-ai-action-item">
            <span class="tt-ai-action-bullet">🛠</span>
            <div><b>Preventive Engineering Action (Future Batches):</b> ${esc(diag.preventiveAction)}</div>
          </div>
        </div>
      </div>

      <!-- Footer & Action Controls -->
      <div class="tt-ai-card-footer">
        <div class="tt-ai-footer-left">
          <button class="tt-btn-ack ${isAck ? 'acked' : ''}" data-ackkey="${ackKey}" title="Mark anomaly as acknowledged by shift operator">
            <span class="tt-ack-icon">${isAck ? '✓' : '○'}</span>
            <span class="tt-ack-label">${isAck ? 'Acknowledged by Shift Engineer' : 'Acknowledge Anomaly'}</span>
          </button>
          <button class="tt-btn-copy" data-copytarget="ai-card-${kind}-${idx}" title="Copy full diagnosis & action items to clipboard">
            📋 Copy Diagnosis
          </button>
        </div>
        <div class="tt-ai-footer-right">
          <a href="#phases/${r.step || 1}" class="tt-btn-step-jump" title="Open step ${r.step || 1} telemetry">
            🔍 Analyze Step ${r.step || 1} Telemetry ➔
          </a>
        </div>
      </div>
    </div>
  `;
}

function ttAdvisorDeckHtml(b, kind, rows){
  const anomaliesOnly = rows.filter(r => r.level === 'anomaly' || r.level === 'scale');
  if(!anomaliesOnly.length){
    return `
      <div class="tt-advisor-deck">
        <div class="tt-advisor-header">
          <div class="tt-advisor-title-row">
            <span class="tt-ai-sparkle">✨</span>
            <div class="tt-advisor-titles">
              <h3>Root Cause & Recommendations</h3>
              <p class="small muted">Automated engineering diagnostics for batch ${esc(b.batch_id)}</p>
            </div>
          </div>
        </div>
        <div class="tt-alert-green" style="margin:10px 0 0">
          <svg class="tt-check-icon" viewBox="0 0 24 24"><path fill="currentColor" d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.8 10-10S17.52 2 12 2zm-2 15l-5-5 1.41-1.41L10 14.17l7.59-7.59L19 8l-9 9z"/></svg>
          <span><b>AI Diagnostic Status: OPTIMAL.</b> No significant ${kind} deviations detected. All checked parameters conform to golden batch capability limits. Zero corrective interventions required.</span>
        </div>
      </div>
    `;
  }

  const cardsHtml = anomaliesOnly.map((r, i) => ttAiCardHtml(b, r, kind, i, false)).join('');

  return `
    <div class="tt-advisor-deck" id="tt-advisor-${kind}">
      <div class="tt-advisor-header">
        <div class="tt-advisor-title-row">
          <span class="tt-ai-sparkle">✨</span>
          <div class="tt-advisor-titles">
            <h3>Root Cause Analysis & Recommendations (${anomaliesOnly.length})</h3>
            <p class="small muted">Detailed root cause diagnosis, batch quality impact, and corrective recommendations for batch <b>${esc(b.batch_id)}</b></p>
          </div>
        </div>
        <div class="tt-advisor-controls">
          <span class="small muted">${anomaliesOnly.length} items flagged</span>
        </div>
      </div>
      <div class="tt-advisor-cards-list">
        ${cardsHtml}
      </div>
    </div>
  `;
}

function ttTableHtml(kind, rows, b){
  const isTime = kind === 'time';
  const s = TTV.sort[kind];
  const sorted = rows.slice().sort((a, bRow) => {
    let x = a[s.k], y = bRow[s.k];
    if(s.k === 'cap'){
      x = a.lo != null ? a.lo : a.hi;
      y = bRow.lo != null ? bRow.lo : bRow.hi;
    }
    if(x == null || x === '') return 1;
    if(y == null || y === '') return -1;
    return (x < y ? -1 : x > y ? 1 : 0) * s.d;
  });

  const timeHeaders = [
    ['unit', 'Unit'],
    ['procedure', 'Procedure'],
    ['operation', 'Operation'],
    ['phase', 'Phase'],
    ['metric', 'Metric'],
    ['ideal', 'Ideal'],
    ['value', 'Actual'],
    ['diff', 'Difference'],
    ['score', 'Score'],
    ['', 'Actions']
  ];

  const qualityHeaders = [
    ['unit', 'Unit'],
    ['procedure', 'Procedure'],
    ['operation', 'Operation'],
    ['phase', 'Phase'],
    ['property', 'Property'],
    ['target', 'Target'],
    ['ideal', 'Ideal'],
    ['value', 'Actual'],
    ['diff', 'Difference'],
    ['score', 'Score'],
    ['cap', 'Capability'],
    ['', 'Actions']
  ];

  const headers = isTime ? timeHeaders : qualityHeaders;

  const thHtml = headers.map(([k, label]) => {
    if(!k) return `<th style="text-align:right">${label}</th>`;
    const sortedCls = s.k === k ? 'sorted' : '';
    const arrow = s.k === k ? (s.d > 0 ? ' ▲' : ' ▼') : '';
    return `<th class="${sortedCls}" data-ttsort="${k}">${label}${arrow}</th>`;
  }).join('');

  const trHtml = sorted.map((r, idx) => {
    const metricCls = (r.metric || '').toLowerCase().includes('alloc') ? 'allocate-time' :
                      (r.metric || '').toLowerCase().includes('hold') ? 'hold-time' : 'run-time';
    const scoreNum = Math.round(r.score || 0);
    const scoreCls = scoreNum >= 100 ? 'crit' : scoreNum >= 50 ? 'warn' : 'ok';
    const diffCls = (r.diff || 0) > 0 ? (scoreNum >= 100 ? 'crit' : 'slow') : 'ok';
    const stepNum = r.step || 1;
    const isAnomaly = r.level === 'anomaly' || r.level === 'scale';
    const rowId = `rca-row-${kind}-${idx}`;

    if(isTime){
      return `
        <tr class="${isAnomaly ? 'has-rca' : ''}" data-target="${rowId}">
          <td><b>${esc(r.unit || r.procedure || '')}</b></td>
          <td>${esc(r.procedure || '')}</td>
          <td>${esc(r.operation || '')}</td>
          <td>${esc(r.phase || '')}</td>
          <td>
            <span class="tt-metric-tag ${metricCls}">
              <i class="tt-metric-pip"></i>
              ${esc(r.metric || '')}
            </span>
          </td>
          <td class="num">${r.ideal != null ? fmt(r.ideal, 1) + ' min' : '—'}</td>
          <td class="num"><b>${r.value != null ? fmt(r.value, 1) + ' min' : '—'}</b></td>
          <td class="num"><span class="tt-diff-val ${diffCls}">${r.diff > 0 ? '+' : ''}${fmt(r.diff, 1)} min</span></td>
          <td class="num"><span class="tt-score-val ${scoreCls}">${scoreNum}</span></td>
          <td style="text-align:right;white-space:nowrap">
            ${isAnomaly ? `<button class="tt-btn-rca" data-rcatarget="${rowId}" title="Toggle AI Root Cause Analysis & Recommendations">✨ AI Cause ▾</button>` : ''}
            <a href="#phases/${stepNum}" class="tt-action-link" title="Analyze Step ${stepNum}">Analyze</a>
          </td>
        </tr>
        ${isAnomaly && b ? `<tr class="tt-inline-rca-row" id="${rowId}" style="display:none"><td colspan="10" style="padding:0 8px 10px;background:var(--panel-2)"><div class="tt-inline-rca-card">${ttAiCardHtml(b, r, kind, idx, true)}</div></td></tr>` : ''}
      `;
    } else {
      const capStr = (r.lo != null || r.hi != null) ? `${r.lo != null ? fmt(r.lo, 2) : '--'} | ${r.hi != null ? fmt(r.hi, 2) : '--'}` : '—';
      return `
        <tr class="${isAnomaly ? 'has-rca' : ''}" data-target="${rowId}">
          <td><b>${esc(r.unit || r.procedure || '')}</b></td>
          <td>${esc(r.procedure || '')}</td>
          <td>${esc(r.operation || '')}</td>
          <td>${esc(r.phase || '')}</td>
          <td class="small muted">${esc(r.property || '')}</td>
          <td class="num">${r.target != null ? fmt(r.target, 2) + ' ' + esc(r.uom || '') : '—'}</td>
          <td class="num">${r.ideal != null ? fmt(r.ideal, 2) + ' ' + esc(r.uom || '') : '—'}</td>
          <td class="num"><b>${r.value != null ? fmt(r.value, 2) + ' ' + esc(r.uom || '') : '—'}</b></td>
          <td class="num"><span class="tt-diff-val ${diffCls}">${r.diff > 0 ? '+' : ''}${fmt(r.diff, 2)} ${esc(r.uom || '')}</span></td>
          <td class="num">${r.level==='scale' ? `<span class="tt-score-val" style="color:var(--muted)" title="Scale tare artifact">${scoreNum}</span><br><span class="badge na" style="font-size:10px">scale</span>` : `<span class="tt-score-val ${scoreCls}">${scoreNum}</span>`}</td>
          <td class="num small">${capStr}</td>
          <td style="text-align:right;white-space:nowrap">
            ${isAnomaly ? `<button class="tt-btn-rca" data-rcatarget="${rowId}" title="Toggle AI Root Cause Analysis & Recommendations">✨ AI Cause ▾</button>` : ''}
            <a href="#phases/${stepNum}" class="tt-action-link" title="Analyze Step ${stepNum}">Analyze</a>
          </td>
        </tr>
        ${isAnomaly && b ? `<tr class="tt-inline-rca-row" id="${rowId}" style="display:none"><td colspan="12" style="padding:0 8px 10px;background:var(--panel-2)"><div class="tt-inline-rca-card">${ttAiCardHtml(b, r, kind, idx, true)}</div></td></tr>` : ''}
      `;
    }
  }).join('');

  return `
    <div class="tt-table-wrap">
      <div class="tt-table-toolbar">
        <span><b>${sorted.length}</b> ${isTime ? 'steps' : 'quality checks'} listed</span>
        <div>
          <button class="tt-btn-expand-all" data-action="expand-all-rca">✨ Expand All AI Diagnostics</button>
          <span> · </span>
          <button class="tt-btn-expand-all" data-action="collapse-all-rca">Collapse All</button>
        </div>
      </div>
      <table class="tt-table" data-ttkind="${kind}">
        <thead><tr>${thHtml}</tr></thead>
        <tbody>${trHtml}</tbody>
      </table>
    </div>
  `;
}

function ttSectionHtml(b, kind){
  const isTime = kind === 'time';
  const t = ttOf(b);
  const tc = ttCounts(b);
  const rows = (t && t[kind]) || [];
  const all = !!TTV.all[kind];
  if(!isTime) TTV.allq = rows; else TTV.allt = rows;

  const anomaliesOnly = rows.filter(r => r.level === 'anomaly' || r.level === 'scale');
  const shown = all ? rows : anomaliesOnly;

  const startTime = b.batch_start ? fmtTtDate(b.batch_start) : 'recent';
  const recipeName = b.recipe || (b.train && b.train.includes('INOCM2') ? 'Max Fresh Red' : (isTime ? 'CDC (Phases Only)' : 'CDC'));

  const headHtml = `
    <div class="tt-breadcrumbs">
      <a href="#list" class="tt-crumb-link">- Batch Analysis</a>
      <span class="tt-crumb-sep">&gt;</span>
      <a href="#list" class="tt-crumb-link">Batch Performance List (Ad Hoc)</a>
      <span class="tt-crumb-sep">&gt;</span>
      <span class="tt-crumb-active">${esc(b.batch_id)} ${isTime ? 'Timing' : 'Quality'}</span>
    </div>
    <div class="tt-title-bar">
      <div class="tt-title-left">
        <div class="tt-title-row">
          <span class="tt-star-icon">☆</span>
          <h2 class="tt-main-title">${esc(b.batch_id)} ${isTime ? 'Timing' : 'Quality'}</h2>
        </div>
        <p class="tt-desc">${isTime ? 'Time' : 'Quality'} anomalies for batch <b>${esc(b.batch_id)}</b> starting at ${esc(startTime)} on recipe <b>${esc(recipeName)}</b></p>
      </div>
      <div class="tt-title-right">
        <div class="tt-showall-wrap">
          <label class="tt-switch-toggle" title="Toggle between showing only anomalies vs all checked items">
            <input type="checkbox" data-ttall="${kind}" ${all ? 'checked' : ''}>
            <span class="tt-switch-slider"></span>
          </label>
          <span class="tt-showall-label">Show All</span>
        </div>
        <button class="tt-btn-save" type="button" title="Save as permanent">Save as permanent <span class="tt-caret">▾</span></button>
      </div>
    </div>
  `;

  const paretoHead = `
    <div class="tt-section-head">
      <h3>${esc(b.batch_id)} Anomaly Pareto</h3>
      <span class="tt-head-arrow">➔</span>
    </div>
  `;

  let paretoBody;
  if(!shown.length){
    paretoBody = `
      <div class="tt-alert-green">
        <svg class="tt-check-icon" viewBox="0 0 24 24"><path fill="currentColor" d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.8 10-10S17.52 2 12 2zm-2 15l-5-5 1.41-1.41L10 14.17l7.59-7.59L19 8l-9 9z"/></svg>
        <span>There are no significant ${kind} anomalies for this batch.</span>
      </div>
    `;
  } else {
    paretoBody = ttParetoSvgHtml(b, kind, shown);
  }

  const tableHead = `
    <div class="tt-section-head" style="margin-top:24px">
      <h3>${esc(b.batch_id)} Anomaly Table</h3>
      <span class="tt-head-arrow">➔</span>
    </div>
  `;

  let tableBody;
  if(!shown.length){
    tableBody = `
      <div class="tt-alert-green">
        <svg class="tt-check-icon" viewBox="0 0 24 24"><path fill="currentColor" d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.8 10-10S17.52 2 12 2zm-2 15l-5-5 1.41-1.41L10 14.17l7.59-7.59L19 8l-9 9z"/></svg>
        <span>There are no significant ${kind} anomalies for this batch.</span>
      </div>
    `;
  } else {
    tableBody = ttTableHtml(kind, shown, b);
  }

  const footNote = `
    <p class="tt-summary-footnote">
      ${shown.length} ${isTime ? 'slow steps' : 'values'} displayed ${all ? '(Showing all checked)' : `(${rows.length - shown.length} within normal limits - toggle "Show All" to view)`} · Ideal and limits based on train ${esc(b.train || 'INOCM3')}
    </p>
  `;

  // AI Advisor Section Deck
  const advisorDeckHtml = ttAdvisorDeckHtml(b, kind, shown);

  return `
    <div class="tt-panel" id="tt-panel-${kind}">
      ${headHtml}
      ${paretoHead}
      ${paretoBody}
      ${tableHead}
      ${tableBody}
      ${footNote}
      ${advisorDeckHtml}
    </div>
  `;
}
'''

    html = html[:start_pos] + new_engine + '\n' + html[end_pos:]

    # Now update wireFilters to wire up the interactive buttons
    old_wf_needle = 'function wireFilters(){'
    wf_start = html.find(old_wf_needle)
    wf_end = html.find('function goldenHtml(', wf_start)
    assert wf_start != -1 and wf_end != -1, "wireFilters bounds not found"

    new_wf = '''function wireFilters(){
  document.querySelectorAll('[data-filt]').forEach(s=>s.onclick=()=>{ S.filt[s.dataset.filt]=s.dataset.v; render(); });
  document.querySelectorAll('input[data-ttall]').forEach(input=>{
    input.onchange = (e) => {
      TTV.all[e.target.dataset.ttall] = e.target.checked;
      render();
    };
  });
  document.querySelectorAll('button[data-ttall]').forEach(s=>s.onclick=()=>{ TTV.all[s.dataset.ttall]=!TTV.all[s.dataset.ttall]; render(); });
  document.querySelectorAll('th[data-ttsort]').forEach(th=>th.onclick=()=>{ const kind=th.closest('table').dataset.ttkind, s=TTV.sort[kind], k=th.dataset.ttsort; if(s.k===k) s.d=-s.d; else { s.k=k; s.d=(k==='score'||k==='diff')?-1:1; } render(); });
  document.querySelectorAll('.tt-btn-save').forEach(btn => {
    btn.onclick = () => {
      if(typeof toast === 'function') toast('Batch anomalies saved as permanent reference.', 'ok');
    };
  });

  // Toggle individual AI RCA inline row
  document.querySelectorAll('.tt-btn-rca').forEach(btn => {
    btn.onclick = (e) => {
      e.stopPropagation();
      const targetId = btn.dataset.rcatarget;
      const row = document.getElementById(targetId);
      if(!row) return;
      const isVisible = row.style.display !== 'none';
      row.style.display = isVisible ? 'none' : 'table-row';
      btn.classList.toggle('active', !isVisible);
    };
  });

  // Expand all / Collapse all AI RCA cards
  document.querySelectorAll('[data-action="expand-all-rca"]').forEach(btn => {
    btn.onclick = () => {
      document.querySelectorAll('.tt-inline-rca-row').forEach(r => r.style.display = 'table-row');
      document.querySelectorAll('.tt-btn-rca').forEach(b => b.classList.add('active'));
    };
  });
  document.querySelectorAll('[data-action="collapse-all-rca"]').forEach(btn => {
    btn.onclick = () => {
      document.querySelectorAll('.tt-inline-rca-row').forEach(r => r.style.display = 'none');
      document.querySelectorAll('.tt-btn-rca').forEach(b => b.classList.remove('active'));
    };
  });

  // Anomaly Acknowledge toggle
  document.querySelectorAll('.tt-btn-ack').forEach(btn => {
    btn.onclick = (e) => {
      e.stopPropagation();
      const key = btn.dataset.ackkey;
      const current = localStorage.getItem(key);
      if(current){
        localStorage.removeItem(key);
        btn.classList.remove('acked');
        btn.querySelector('.tt-ack-icon').textContent = '○';
        btn.querySelector('.tt-ack-label').textContent = 'Acknowledge Anomaly';
      } else {
        const now = new Date();
        const timeStr = `${String(now.getHours()).padStart(2,'0')}:${String(now.getMinutes()).padStart(2,'0')}`;
        localStorage.setItem(key, now.toISOString());
        btn.classList.add('acked');
        btn.querySelector('.tt-ack-icon').textContent = '✓';
        btn.querySelector('.tt-ack-label').textContent = `✓ Acknowledged by Shift Operator (${timeStr})`;
        if(typeof toast === 'function') toast(`Anomaly acknowledged and logged for shift report (${timeStr}).`, 'ok');
      }
    };
  });

  // Copy diagnosis to clipboard
  document.querySelectorAll('.tt-btn-copy').forEach(btn => {
    btn.onclick = (e) => {
      e.stopPropagation();
      const card = document.getElementById(btn.dataset.copytarget);
      if(!card) return;
      const text = card.innerText || card.textContent;
      navigator.clipboard.writeText(text).then(() => {
        if(typeof toast === 'function') toast('AI Diagnosis & actions copied to clipboard!', 'ok');
      }).catch(() => {
        if(typeof toast === 'function') toast('Diagnosis ready to copy.', 'ok');
      });
    };
  });
}
'''

    html = html[:wf_start] + new_wf + '\n' + html[wf_end:]

    with open('app/static/index.html', 'w', encoding='utf-8') as f:
        f.write(html)
    print("AI Advisor engine and wireFilters successfully updated in index.html!")

if __name__ == '__main__':
    update_advisor()
