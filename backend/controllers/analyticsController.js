import { pythonClient } from '../services/pythonClient.js';
import { Experiment } from '../models/Experiment.js';
import { isDbConnected } from '../config/db.js';

export const runBenchmarkExperiment = async (req, res) => {
  try {
    const {
      numDrones = 6,
      numVictims = 8,
      faultProbability = 0.35,
      commReliability = 0.90,
      disasterSeverity = 'HIGH',
      simulationDurationSec = 60,
      randomSeed = 42,
      numSeeds = 3
    } = req.body;

    let pythonRes;
    const payload = {
      numDrones,
      numVictims,
      faultProbability,
      commReliability,
      disasterSeverity,
      simulationDurationSec,
      randomSeed,
      numSeeds
    };
    try {
      pythonRes = await pythonClient.post('/experiments/benchmark', payload);
    } catch (e1) {
      try {
        pythonRes = await pythonClient.post('/experiments/run', payload);
      } catch (e2) {
        throw new Error(`Python service benchmark error: ${e2.message || e1.message}`);
      }
    }

    const expData = pythonRes.data;

    // Persist to MongoDB
    if (isDbConnected && expData.results) {
      const expId = `EXP-${Date.now()}`;
      for (const [baselineName, metrics] of Object.entries(expData.results)) {
        if (baselineName === 'statistical_tests' || baselineName === 'numSeeds' || baselineName === 'seeds') continue;
        await Experiment.create({
          experimentId: `${expId}-${baselineName}`,
          configuration: expData.config,
          baseline: baselineName,
          randomSeed,
          metrics
        }).catch(e => console.warn('[DB Experiment save error]:', e.message));
      }
    }

    res.json(expData);
  } catch (err) {
    console.error('[AnalyticsController] Benchmark execution failed:', err.message);
    return res.status(503).json({
      success: false,
      error: err.message || 'Simulation service unavailable for benchmark execution'
    });
  }
};

export const exportBenchmarkCSV = async (req, res) => {
  try {
    const { results } = req.body;
    if (!results || typeof results !== 'object') {
      return res.status(400).json({ error: 'Results object required for CSV export' });
    }

    const headers = [
      'Baseline',
      'DetectionPrecision',
      'DetectionRecall',
      'F1Score',
      'FalseAlarmRate',
      'DetectionLatencyMs',
      'RoleAdaptationTimeSec',
      'VictimDetectionRatePct',
      'AreaCoveragePct',
      'MissionCompletionRatePct',
      'TaskRecoveryRatePct',
      'EnergyConsumptionJoules',
      'CommOverheadMsgs',
      'DiagnosticInferenceTimeMs'
    ];

    const rows = [];
    for (const [baseline, m] of Object.entries(results)) {
      rows.push([
        baseline,
        m.detectionPrecision,
        m.detectionRecall,
        m.f1Score,
        m.falseAlarmRate,
        m.detectionLatencyMs,
        m.roleAdaptationTimeSec,
        m.victimDetectionRate,
        m.areaCoveragePct,
        m.missionCompletionRate,
        m.taskRecoveryRate,
        m.energyConsumptionJoules,
        m.commOverheadMsgs,
        m.diagnosticInferenceTimeMs
      ].join(','));
    }

    const csvContent = [headers.join(','), ...rows].join('\n');
    res.setHeader('Content-Type', 'text/csv');
    res.setHeader('Content-Disposition', 'attachment; filename="uav_swarm_research_benchmark.csv"');
    res.send(csvContent);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
};

const inMemoryLiveRuns = [];

export const logLiveSimulationRun = async (req, res) => {
  try {
    let metrics = req.body && req.body.step != null ? req.body : null;
    if (!metrics) {
      const pyRes = await pythonClient.get('/simulation/metrics');
      metrics = pyRes.data;
    }
    const entry = {
      runId: `RUN-${Date.now()}`,
      loggedAt: new Date().toISOString(),
      ...metrics
    };
    inMemoryLiveRuns.unshift(entry);
    if (inMemoryLiveRuns.length > 30) inMemoryLiveRuns.pop();

    if (isDbConnected) {
      await Experiment.create({
        experimentId: entry.runId,
        configuration: { numDrones: entry.numDrones, complexity: entry.complexity },
        baseline: entry.baseline || 'LIVE_SIMULATION_RUN',
        randomSeed: entry.seed || 42,
        metrics: entry
      }).catch(e => console.warn('[DB LiveRun save error]:', e.message));
    }

    res.json({ success: true, run: entry, runs: inMemoryLiveRuns });
  } catch (err) {
    res.status(503).json({ success: false, error: err.message || 'Could not log live simulation run' });
  }
};

export const getLiveRuns = async (req, res) => {
  try {
    if (isDbConnected && inMemoryLiveRuns.length === 0) {
      const docs = await Experiment.find({ baseline: 'LIVE_SIMULATION_RUN' }).sort({ createdAt: -1 }).limit(30).lean();
      return res.json({ runs: docs.map(d => d.metrics) });
    }
    res.json({ runs: inMemoryLiveRuns });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
};

export const getExperimentHistory = async (req, res) => {
  try {
    if (isDbConnected) {
      const history = await Experiment.find().sort({ createdAt: -1 }).limit(40).lean();
      return res.json({ history });
    }
    res.json({ history: [] });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
};
