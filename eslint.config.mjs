import js from '@eslint/js';
import globals from 'globals';
import eslintConfigPrettier from 'eslint-config-prettier';

export default [
  {
    ignores: [
      'node_modules/**',
      'dist/**',
      '.venv/**',
      'venv/**',
      '_reference/**',
      'preview-fusion/assets/**',
      'preview-fusion/userscripts/**',
      'preview-fusion/data/**',
      'preview-fusion/_build-history/**',
      // 原样复制的独立静态资源模块（不经 Vite 打包，浏览器原生加载 ESM），不适用站点源码规则
      'preview-fusion/modules/**',
    ],
  },
  js.configs.recommended,
  {
    files: ['preview-fusion/*.cjs'],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'commonjs',
      globals: {
        ...globals.node,
      },
    },
    rules: {
      'no-empty': ['error', { allowEmptyCatch: true }],
      'no-unused-vars': [
        'error',
        { argsIgnorePattern: '^_', caughtErrorsIgnorePattern: '^_', varsIgnorePattern: '^_' },
      ],
    },
  },
  {
    files: ['preview-fusion/longreport.cjs'],
    languageOptions: {
      globals: {
        ...globals.browser,
        league: 'readonly',
        matches: 'readonly',
        byId: 'readonly',
        esc: 'readonly',
        stamp: 'readonly',
        slotDuel: 'readonly',
        JFFLPbpChart: 'readonly',
      },
    },
  },
  {
    files: ['preview-fusion/**/*.js'],
    ignores: ['preview-fusion/entries/*.js'],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'script',
      globals: {
        ...globals.browser,
        module: 'readonly',
        require: 'readonly',
        JFFLUtils: 'writable',
        JFFLSiteNav: 'writable',
        JFFLPlayoffs: 'writable',
        JFFLSeatStatus: 'writable',
        JFFLLeagueRegistry: 'writable',
        JFFLWeekly: 'writable',
        JFFLPbpLegacy: 'writable',
        JFFLPbpSvg: 'writable',
        JFFLPbpChart: 'writable',
        JFFLDualSync: 'writable',
        JFFLFusion: 'writable',
        JFFLPwa: 'writable',
        JFFLStandings: 'writable',
        JFFLMatchDetail: 'writable',
        JFFLAtlasScoring: 'writable',
        JFFLAtlasRadar: 'writable',
        JFFLAtlasKCards: 'writable',
        JFFLAtlasOffensePanels: 'writable',
        JFFLAtlasDefenseKPanels: 'writable',
        JFFLAtlasCenterListModel: 'writable',
        JFFLAtlasCenterListRender: 'writable',
        JFFLAtlasCenterListWeekly: 'writable',
        JFFLAtlasCenterListCompare: 'writable',
        JFFLAtlasCenterListBoard: 'writable',
        JFFLAtlasCenterListViews: 'writable',
        JFFLAtlasCenterListEvents: 'writable',
        JFFLAtlasCenterViewsFields: 'writable',
        JFFLAtlasRosterView: 'writable',
        JFFLAtlasCenterBridge: 'writable',
        JFFLAtlasCenterWeeklyRender: 'writable',
        JFFLAtlasCenterRecapRender: 'writable',
        JFFLAtlasApp: 'writable',
        JFFLMainApp: 'writable',
        JFFLOpsFormat: 'writable',
        JFFLOpsNetwork: 'writable',
        JFFLOpsApp: 'writable',
        JFFLIntelScoring: 'writable',
        JFFLIntelCompiler: 'writable',
        JFFLIntelApp: 'writable',
        JFFLSkin: 'readonly',
        JFFLSkinSet: 'readonly',
        esc: 'readonly',
        fixed: 'readonly',
        stamp: 'readonly',
        avatar: 'readonly',
        images: 'readonly',
        slotDuel: 'readonly',
        openMatch: 'readonly',
        openTeam: 'readonly',
        league: 'readonly',
        teams: 'readonly',
        matches: 'readonly',
        byId: 'readonly',
        manager: 'readonly',
        nickname: 'readonly',
        byeTeams: 'readonly',
      },
    },
    rules: {
      'no-empty': ['error', { allowEmptyCatch: true }],
      'no-unused-vars': [
        'error',
        { argsIgnorePattern: '^_', caughtErrorsIgnorePattern: '^_', varsIgnorePattern: '^_' },
      ],
    },
  },
  {
    files: ['preview-fusion/entries/*.js', 'vite.config.mjs'],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'module',
      globals: {
        ...globals.browser,
        ...globals.node,
      },
    },
    rules: {
      'no-empty': ['error', { allowEmptyCatch: true }],
      'no-unused-vars': [
        'error',
        { argsIgnorePattern: '^_', caughtErrorsIgnorePattern: '^_', varsIgnorePattern: '^_' },
      ],
    },
  },
  {
    files: ['preview-fusion/sw.js'],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'script',
      globals: {
        ...globals.serviceworker,
      },
    },
    rules: {
      'no-empty': ['error', { allowEmptyCatch: true }],
      'no-unused-vars': [
        'error',
        { argsIgnorePattern: '^_', caughtErrorsIgnorePattern: '^_', varsIgnorePattern: '^_' },
      ],
    },
  },
  {
    files: ['preview-fusion/app.js'],
    languageOptions: {
      globals: {
        JFFLMatchCard: 'readonly',
        JFFLWinTrend: 'readonly',
        renderPlayoffs: 'readonly',
      },
    },
  },
  {
    files: ['preview-fusion/playoffs.js'],
    languageOptions: {
      globals: {
        league: 'readonly',
        teams: 'readonly',
        esc: 'readonly',
        avatar: 'readonly',
        manager: 'readonly',
        byId: 'readonly',
        fixed: 'readonly',
        stamp: 'readonly',
        openTeam: 'readonly',
        images: 'readonly',
        JFFLConsolationLadder: 'readonly',
      },
    },
    rules: {
      'no-unused-vars': [
        'error',
        {
          argsIgnorePattern: '^_',
          caughtErrorsIgnorePattern: '^_',
          varsIgnorePattern: '^(?:_|renderPlayoffs$)',
        },
      ],
    },
  },
  {
    files: ['tests/frontend/*.mjs'],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'module',
      globals: {
        ...globals.node,
      },
    },
    rules: {
      'no-empty': ['error', { allowEmptyCatch: true }],
      'no-unused-vars': [
        'error',
        { argsIgnorePattern: '^_', caughtErrorsIgnorePattern: '^_', varsIgnorePattern: '^_' },
      ],
    },
  },
  eslintConfigPrettier,
];
