'use strict';

const path = require('node:path');

const DEFAULT_ROOT =
  path.basename(__dirname) === '.live-release' ? path.dirname(__dirname) : __dirname;
const ROOT = process.env.JFFL_ROOT || DEFAULT_ROOT;
const DATA_DIR = process.env.JFFL_DATA_DIR || path.join(ROOT, 'data');
const LOGS_DIR = process.env.JFFL_LOGS_DIR || path.join(ROOT, 'logs');
const PYTHON_BIN = process.env.JFFL_PYTHON || path.join(ROOT, '.venv', 'bin', 'python');
const BASE_LIST_ROOT = process.env.JFFL_BASE_LIST_ROOT || '/var/lib/jffl/base-list';

module.exports = {
  apps: [
    {
      name: 'jffl-prod',
      cwd: path.join(ROOT, '.live-release'),
      script: PYTHON_BIN,
      args: '-m src.cli serve --host 127.0.0.1 --port 8765 --env prod',
      interpreter: 'none',
      instances: 1,
      exec_mode: 'fork',
      autorestart: true,
      max_memory_restart: '600M',
      env: {
        JFFL_APP_ENV: 'prod',
        JFFL_DB_PATH: path.join(DATA_DIR, 'prod.db'),
        JFFL_AUTO_SYNC: '1',
        JFFL_MIRROR_DB_PATH: path.join(DATA_DIR, 'dev.db'),
        JFFL_SYNC_PAUSE_FILE: '/etc/jffl/sync.paused',
        JFFL_BASE_LIST_DIR: path.join(BASE_LIST_ROOT, 'prod'),
        JFFL_CORE_ROSTER_ENABLED: '1',
        JFFL_CORE_RECAP_DIR: path.join(BASE_LIST_ROOT, 'prod', 'recap'),
        JFFL_DRAFT_DATA_DIR: path.join(BASE_LIST_ROOT, 'prod', 'draft'),
        PYTHONUNBUFFERED: '1',
      },
      out_file: path.join(LOGS_DIR, 'pm2-prod.out.log'),
      error_file: path.join(LOGS_DIR, 'pm2-prod.err.log'),
      merge_logs: true,
    },
    {
      name: 'jffl-dev',
      cwd: ROOT,
      script: PYTHON_BIN,
      args: '-m src.cli serve --host 127.0.0.1 --port 8766 --env dev',
      interpreter: 'none',
      instances: 1,
      exec_mode: 'fork',
      autorestart: true,
      max_memory_restart: '600M',
      env: {
        JFFL_APP_ENV: 'dev',
        JFFL_DB_PATH: path.join(DATA_DIR, 'dev.db'),
        JFFL_AUTO_SYNC: '0',
        JFFL_BASE_LIST_DIR: path.join(BASE_LIST_ROOT, 'dev'),
        JFFL_CORE_ROSTER_ENABLED: '1',
        JFFL_CORE_RECAP_DIR: path.join(BASE_LIST_ROOT, 'dev', 'recap'),
        JFFL_DRAFT_DATA_DIR: path.join(BASE_LIST_ROOT, 'dev', 'draft'),
        PYTHONUNBUFFERED: '1',
      },
      out_file: path.join(LOGS_DIR, 'pm2-dev.out.log'),
      error_file: path.join(LOGS_DIR, 'pm2-dev.err.log'),
      merge_logs: true,
    },
  ],
};
