import express from 'express';
import {
  runBenchmarkExperiment,
  exportBenchmarkCSV,
  getExperimentHistory,
  logLiveSimulationRun,
  getLiveRuns
} from '../controllers/analyticsController.js';

const router = express.Router();

router.post('/run', runBenchmarkExperiment);
router.post('/export-csv', exportBenchmarkCSV);
router.get('/history', getExperimentHistory);
router.post('/log-run', logLiveSimulationRun);
router.get('/runs', getLiveRuns);

export default router;
