import { pythonClient } from './pythonClient.js';
import { Drone } from '../models/Drone.js';
import { Mission } from '../models/Mission.js';
import { FaultEvent } from '../models/FaultEvent.js';
import { CoordinationEvent } from '../models/CoordinationEvent.js';
import { isDbConnected } from '../config/db.js';

class SimulationBridge {
  constructor() {
    this.io = null;
    this.intervalId = null;
    this.isRunning = false;
    this.simSpeed = 1.0;
    this.latestState = null;
    this.lastPersistStep = 0;
  }

  setSocketIO(ioInstance) {
    this.io = ioInstance;
  }

  async start() {
    this.isRunning = true;
    try {
      await pythonClient.post('/simulation/start');
    } catch (e) {
      console.warn('[Bridge] Warning starting python simulation:', e.message);
    }

    if (this.intervalId) clearInterval(this.intervalId);
    
    // Tick at 850ms intervals so third-party observers can clearly follow role swaps & mesh routing
    const intervalMs = Math.max(150, Math.floor(850 / this.simSpeed));
    this.intervalId = setInterval(() => this.tick(), intervalMs);

    if (this.io) {
      this.io.emit('simulation_status', { isRunning: true, speed: this.simSpeed });
    }
  }

  async pause() {
    this.isRunning = false;
    if (this.intervalId) {
      clearInterval(this.intervalId);
      this.intervalId = null;
    }
    try {
      await pythonClient.post('/simulation/pause');
    } catch (e) {
      console.warn('[Bridge] Warning pausing python simulation:', e.message);
    }
    if (this.io) {
      this.io.emit('simulation_status', { isRunning: false, speed: this.simSpeed });
    }
  }

  async setSpeed(speedMultiplier) {
    this.simSpeed = Math.max(0.5, Math.min(5.0, speedMultiplier));
    if (this.isRunning) {
      await this.start();
    }
  }

  async reset(numDrones = 6, seed = 42, buildingComplexity = 'MEDIUM') {
    const wasRunning = this.isRunning;
    this.isRunning = false;
    this.simSpeed = 1.0;
    if (this.intervalId) {
      clearInterval(this.intervalId);
      this.intervalId = null;
    }
    
    try {
      const res = await pythonClient.post('/simulation/reset', {
        numDrones,
        seed,
        buildingComplexity
      });
      this.latestState = res.data.state;
    } catch (e) {
      console.warn('[Bridge] Python reset error:', e.message);
    }

    if (wasRunning) {
      await this.start();
    } else {
      this.isRunning = false;
      if (this.io) {
        this.io.emit('simulation_status', { isRunning: false, speed: this.simSpeed });
        if (this.latestState) this.io.emit('telemetry_update', this.latestState);
      }
    }
  }

  async tick() {
    try {
      const res = await pythonClient.post('/simulation/step', { dt: 0.75 });
      const state = res.data;
      this.latestState = state;

      if (!this.io) return;

      // Broadcast telemetry update
      this.io.emit('telemetry_update', state);

      // Broadcast only newly generated events from THIS tick so role-switch listeners don't replay stale events
      const tickEvents = Array.isArray(state.step_events) ? state.step_events : [];
      if (tickEvents.length > 0) {
        for (const evt of tickEvents) {
          if (evt.eventType === 'ROLE_CHANGED') {
            this.io.emit('role_changed', evt);
          } else if (evt.eventType === 'TASK_REASSIGNMENT_REQUESTED') {
            this.io.emit('task_reallocation_requested', evt);
          } else if (evt.eventType === 'TASK_REASSIGNED') {
            this.io.emit('task_reassigned', evt);
            this.io.emit('work_reallocated', evt);
          } else if (evt.eventType === 'FAULT_INJECTED') {
            this.io.emit('anomaly_detected', evt);
          } else if (evt.eventType === 'AUTONOMOUS_WORK_REALLOCATION') {
            this.io.emit('work_reallocated', evt);
          }
        }
      }

      // Persist significant periodic snapshots to MongoDB every 10 steps
      if (isDbConnected && state.step - this.lastPersistStep >= 10) {
        this.lastPersistStep = state.step;
        this.persistSnapshot(state).catch(e => console.warn('[DB Persist error]:', e.message));
      }
    } catch (err) {
      // Python microservice might be restarting or paused
    }
  }

  async persistSnapshot(state) {
    if (!state || !state.drones) return;
    for (const d of state.drones) {
      const dId = d.droneId || d.drone_id;
      await Drone.findOneAndUpdate(
        { droneId: dId },
        {
          droneId: dId,
          position: { x: d.x, y: d.y, z: 20 },
          currentRole: d.currentRole || d.current_role,
          battery: d.battery,
          capabilityVector: d.capabilities,
          operationalStatus: d.operationalStatus || d.operational_status,
          diagnosticConfidence: d.diagnostic_confidence,
          assignedTasks: d.assigned_tasks,
          feasibleRoles: d.feasible_roles
        },
        { upsert: true, new: true }
      );
    }
  }
}

export const simulationBridge = new SimulationBridge();
