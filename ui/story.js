/* ==========================================================================
   RedTag — Single-Page Interactive Promotion Proof App
   Plain JavaScript (ES6), zero build step, isolated API + Mock Replay Engine
   ========================================================================== */

(function () {
  'use strict';

  /* ------------------------------------------------------------------------
     Configuration
     Live by default (served by the RedTag API). ?mock=1 replays the fixtures;
     ?demo=1 shows the fixture-state drawer (never on the live page by default,
     because fixture data under a "Live on Medusa" bar would mislead).
     ------------------------------------------------------------------------ */
  const QS = new URLSearchParams(window.location.search);
  let MOCK = QS.get('mock') === '1';
  const DEMO = QS.get('demo') === '1' || MOCK;

  /* ------------------------------------------------------------------------
     Exact Fixtures (Real Medusa v2.23.2 output — never invented)
     ------------------------------------------------------------------------ */
  const BASE_ENGINE = {
    online: true,
    engine: 'medusa',
    version: '2.23.2',
    version_source:
      'installed @medusajs/medusa package.json (engine\\medusa\\app\\node_modules\\@medusajs\\medusa\\package.json)',
    adapter_version: '0.1.0',
    config_hash: '106dd205e7686bd5ac5e9d3831e569d59a00213a689b9bc69346e0d3a916156f',
    declared_config_hash: '106dd205e7686bd5ac5e9d3831e569d59a00213a689b9bc69346e0d3a916156f',
    matches_declared: true,
  };

  const BASE_SCENARIO = {
    name: 'worked_example',
    synthetic: true,
    currency: 'inr',
    catalogue: [
      {
        handle: 'body-lotion',
        title: 'Body lotion',
        sku: 'LOTION-200',
        price: 500.0,
        cost: 250.0,
      },
    ],
    promotions: [
      {
        key: 'P1',
        code: 'RT-P1-B2G1-LOTION',
        type: 'buyget',
        title: 'Buy 2, get 1 free (body lotion)',
        detail: 'Every 2 bought unlocks 1 free. Up to 2 free per order.',
      },
      {
        key: 'P2',
        code: 'RT-P2-300-OFF-1500',
        type: 'standard',
        title: '₹300 off orders of ₹1,500+',
        detail: 'Applies when the order total (subtotal) is ₹1,500 or more.',
      },
    ],
    intent_note:
      '“Buy 2, get 1 free (body lotion)” works as written; “₹300 off orders of ₹1,500+” should only count what the customer actually spends after free items and item discounts.',
    intent_note_raw:
      'P1: buy 2 lotions, get 1 free (up to 2 free per cart). P2: 300 off when the cart total AFTER item discounts is at least 1500.',
    known_good: [
      {
        name: '2 lotions, no promotion',
        items: { 'body-lotion': 2 },
        expected_promotions: [],
        expected_adjustments: {},
      },
      {
        name: '3 lotions, P1 only',
        items: { 'body-lotion': 3 },
        expected_promotions: ['P1'],
        expected_adjustments: { P1: 500.0 },
      },
      {
        name: '6 lotions, P1 twice + P2',
        items: { 'body-lotion': 6 },
        expected_promotions: ['P1', 'P2'],
        expected_adjustments: { P1: 1000.0, P2: 300.0 },
      },
    ],
    bounds: {
      max_units_per_sku: 6,
      max_total_units: 20,
      skus: null,
    },
    skus: ['body-lotion'],
    not_checked: [
      'usage limits and budgets',
      'returns and refunds',
      'customer groups',
      'channels and dates',
      'loyalty and store credit',
    ],
  };

  const BASE_BASKETS = [
    {
      items: { 'body-lotion': 1 },
      basket_key: 'body-lotionx1',
      run_id: 162,
      status: 'cleared',
      engine_paid: 500.0,
      intended_paid: 500.0,
      engine_contribution: 250.0,
      intended_contribution: 250.0,
      discounts: {},
    },
    {
      items: { 'body-lotion': 2 },
      basket_key: 'body-lotionx2',
      run_id: 163,
      status: 'cleared',
      engine_paid: 1000.0,
      intended_paid: 1000.0,
      engine_contribution: 500.0,
      intended_contribution: 500.0,
      discounts: {},
    },
    {
      items: { 'body-lotion': 3 },
      basket_key: 'body-lotionx3',
      run_id: 164,
      status: 'finding_candidate',
      engine_paid: 700.0,
      intended_paid: 1000.0,
      engine_contribution: -50.0,
      intended_contribution: 250.0,
      discounts: {
        'RT-P1-B2G1-LOTION': 500.0,
        'RT-P2-300-OFF-1500': 300.0,
      },
    },
    {
      items: { 'body-lotion': 4 },
      basket_key: 'body-lotionx4',
      run_id: 165,
      status: 'cleared',
      engine_paid: 1200.0,
      intended_paid: 1200.0,
      engine_contribution: 200.0,
      intended_contribution: 200.0,
      discounts: {
        'RT-P1-B2G1-LOTION': 500.0,
        'RT-P2-300-OFF-1500': 300.0,
      },
    },
    {
      items: { 'body-lotion': 5 },
      basket_key: 'body-lotionx5',
      run_id: 166,
      status: 'cleared',
      engine_paid: 1700.0,
      intended_paid: 1700.0,
      engine_contribution: 450.0,
      intended_contribution: 450.0,
      discounts: {
        'RT-P1-B2G1-LOTION': 500.0,
        'RT-P2-300-OFF-1500': 300.0,
      },
    },
    {
      items: { 'body-lotion': 6 },
      basket_key: 'body-lotionx6',
      run_id: 167,
      status: 'cleared',
      engine_paid: 1700.0,
      intended_paid: 1700.0,
      engine_contribution: 200.0,
      intended_contribution: 200.0,
      discounts: {
        'RT-P1-B2G1-LOTION': 1000.0,
        'RT-P2-300-OFF-1500': 300.0,
      },
    },
  ];

  const BASE_FINDING = {
    scan_id: 'scan_20261212T170126_8942c5',
    basket: { 'body-lotion': 3 },
    basket_key: 'body-lotionx3',
    class: 'order_of_operations',
    source: 'enumeration',
    status: 'confirmed',
    reproduced: true,
    run_ids: [164, 168],
    engine_version: '2.23.2',
    config_hash: '106dd205e7686bd5ac5e9d3831e569d59a00213a689b9bc69346e0d3a916156f',
    engine_receipt: {
      cart_id: 'cart_01M9NK7PYQS05EK41RCS8SB1NM',
      currency_code: 'inr',
      items: { 'body-lotion': 3 },
      subtotal: 1500.0,
      item_subtotal: 1500.0,
      discount_total: 800.0,
      total: 700.0,
      promotions_applied: ['RT-P1-B2G1-LOTION', 'RT-P2-300-OFF-1500'],
      adjustments: [
        {
          code: 'RT-P1-B2G1-LOTION',
          promotion_id: 'promo_01M9NK7JWJP4HE1F7A87W2HJJS',
          item: 'body-lotion',
          amount: 500.0,
        },
        {
          code: 'RT-P2-300-OFF-1500',
          promotion_id: 'promo_01M9NK7JZQP3AA7KFHE8RRBQW2',
          item: 'body-lotion',
          amount: 300.0,
        },
      ],
    },
    intended_receipt: {
      items: { 'body-lotion': 3 },
      subtotal: 1500.0,
      discounts: { 'RT-P1-B2G1-LOTION': 500.0 },
      total: 1000.0,
      free_units: { 'body-lotion': 1.0 },
      applied: ['RT-P1-B2G1-LOTION'],
    },
    engine_contribution: {
      paid: 700.0,
      cost_of_goods: 500.0,
      cost_of_free_goods: 250.0,
      reward_liabilities: 0.0,
      contribution: -50.0,
      free_units: { 'body-lotion': 1.0 },
      formula: 'paid - cost of goods - cost of free goods - declared reward liabilities',
    },
    intended_contribution: {
      paid: 1000.0,
      cost_of_goods: 500.0,
      cost_of_free_goods: 250.0,
      reward_liabilities: 0.0,
      contribution: 250.0,
      free_units: { 'body-lotion': 1.0 },
      formula: 'paid - cost of goods - cost of free goods - declared reward liabilities',
    },
    confirmed_loss: 50.0,
    shortfall_vs_intent: 300.0,
    unexpected_promotions: ['RT-P2-300-OFF-1500'],
    missing_promotions: [],
    id: 'fnd_dd47a76a86',
    explain: {
      headline: 'Customer should pay ₹1,000. Medusa charged ₹700.',
      impact: 'You lose ₹50 on every order like this.',
      why: 'The “₹300 off orders of ₹1,500+” offer checks the basket total before the free item is taken off: Medusa sees ₹1,500, but after the free item the customer is only spending ₹1,000, below the ₹1,500 you intended.',
    },
  };

  const BASE_KNOWN_GOOD_BASELINE = [
    {
      name: '2 lotions, no promotion',
      items: { 'body-lotion': 2 },
      expected: {},
      observed: {},
      passed: true,
      run_id: 159,
    },
    {
      name: '3 lotions, P1 only',
      items: { 'body-lotion': 3 },
      expected: { P1: 500.0 },
      observed: { P1: 500.0, P2: 300.0 },
      passed: false,
      run_id: 160,
    },
    {
      name: '6 lotions, P1 twice + P2',
      items: { 'body-lotion': 6 },
      expected: { P1: 1000.0, P2: 300.0 },
      observed: { P1: 1000.0, P2: 300.0 },
      passed: true,
      run_id: 161,
    },
  ];

  const FIX_5B_SWITCH_OFF = {
    finding_id: 'fnd_dd47a76a86',
    changeset: {
      changes: [
        {
          op: 'set_promotion_status',
          promotion: 'RT-P2-300-OFF-1500',
          status: 'inactive',
        },
      ],
      explanation: 'Switch the order-total offer off.',
    },
    status: 'exploit_blocked_intent_regression_failed',
    source: 'human',
    llm: {},
    prediction: {
      label: 'model prediction under learned engine semantics (not engine evidence)',
      semantics: { threshold_basis: 'pre_discount' },
      baskets: [
        {
          kind: 'finding',
          items: { 'body-lotion': 3 },
          predicted_total: 1000.0,
          predicted_discounts: { 'RT-P1-B2G1-LOTION': 500.0 },
          predicted_contribution: 250.0,
          pass: true,
        },
        {
          kind: 'known_good',
          name: '2 lotions, no promotion',
          items: { 'body-lotion': 2 },
          predicted_discounts: {},
          expected: {},
          pass: true,
        },
        {
          kind: 'known_good',
          name: '3 lotions, P1 only',
          items: { 'body-lotion': 3 },
          predicted_discounts: { P1: 500.0 },
          expected: { P1: 500.0 },
          pass: true,
        },
        {
          kind: 'known_good',
          name: '6 lotions, P1 twice + P2',
          items: { 'body-lotion': 6 },
          predicted_discounts: { P1: 1000.0 },
          expected: { P1: 1000.0, P2: 300.0 },
          pass: false,
        },
      ],
      finding_blocked: true,
      known_good_preserved: false,
      note: '',
    },
    validation_errors: [],
    id: 'fix_2eda708211',
    approval: {
      decision: 'approve',
      by: 'Store manager',
      at: '2026-12-12T17:04:08.397444+00:00',
      note: '',
    },
    applied_at: '2026-12-12T17:04:11.703415+00:00',
    rolled_back: true,
    regression: {
      failing: [
        {
          finding_id: 'fnd_dd47a76a86',
          items: { 'body-lotion': 3 },
          run_id: 169,
          before_total: 700.0,
          after_total: 1000.0,
          after_discounts: { 'RT-P1-B2G1-LOTION': 500.0 },
          after_contribution: 250.0,
          pass: true,
        },
      ],
      known_good: [
        {
          name: '2 lotions, no promotion',
          items: { 'body-lotion': 2 },
          expected: {},
          observed: {},
          passed: true,
          run_id: 170,
        },
        {
          name: '3 lotions, P1 only',
          items: { 'body-lotion': 3 },
          expected: { P1: 500.0 },
          observed: { P1: 500.0 },
          passed: true,
          run_id: 171,
        },
        {
          name: '6 lotions, P1 twice + P2',
          items: { 'body-lotion': 6 },
          expected: { P1: 1000.0, P2: 300.0 },
          observed: { P1: 1000.0 },
          passed: false,
          run_id: 172,
        },
      ],
      bounds: {
        baskets: 6,
        cleared: 3,
        below_floor: [],
        gives_less_than_intended: [
          {
            items: { 'body-lotion': 4 },
            basket_key: 'body-lotionx4',
            run_id: 175,
            engine_total: 1500.0,
            intended_total: 1200.0,
            engine_contribution: 500.0,
            missing_promotions: ['RT-P2-300-OFF-1500'],
            unexpected_promotions: [],
          },
          {
            items: { 'body-lotion': 5 },
            basket_key: 'body-lotionx5',
            run_id: 177,
            engine_total: 2000.0,
            intended_total: 1700.0,
            engine_contribution: 750.0,
            missing_promotions: ['RT-P2-300-OFF-1500'],
            unexpected_promotions: [],
          },
          {
            items: { 'body-lotion': 6 },
            basket_key: 'body-lotionx6',
            run_id: 178,
            engine_total: 2000.0,
            intended_total: 1700.0,
            engine_contribution: 500.0,
            missing_promotions: ['RT-P2-300-OFF-1500'],
            unexpected_promotions: [],
          },
        ],
        bounds: { max_units_per_sku: 6, max_total_units: 20, skus: null },
      },
      exploit_blocked: true,
      intent_preserved: false,
      duration_s: 3.36,
    },
    warnings: [
      'gives less than intended on 3 basket(s) within bounds: body-lotionx4, body-lotionx5, body-lotionx6',
    ],
  };

  const FIX_5C_TOTAL_ATTR = {
    finding_id: 'fnd_dd47a76a86',
    changeset: {
      changes: [
        {
          op: 'update_promotion_rule',
          promotion: 'RT-P2-300-OFF-1500',
          scope: 'rules',
          attribute: 'subtotal',
          new_attribute: 'total',
          new_operator: null,
          new_values: null,
        },
      ],
      explanation: 'Compare against the cart total instead of the subtotal.',
    },
    status: 'not_fixed',
    source: 'human',
    llm: {},
    prediction: {
      label: 'model prediction under learned engine semantics (not engine evidence)',
      semantics: { threshold_basis: 'pre_discount' },
      baskets: [
        {
          kind: 'finding',
          items: { 'body-lotion': 3 },
          predicted_total: 700.0,
          predicted_discounts: { 'RT-P1-B2G1-LOTION': 500.0, 'RT-P2-300-OFF-1500': 300.0 },
          predicted_contribution: -50.0,
          pass: false,
        },
        {
          kind: 'known_good',
          name: '2 lotions, no promotion',
          items: { 'body-lotion': 2 },
          predicted_discounts: {},
          expected: {},
          pass: true,
        },
        {
          kind: 'known_good',
          name: '3 lotions, P1 only',
          items: { 'body-lotion': 3 },
          predicted_discounts: { P1: 500.0, P2: 300.0 },
          expected: { P1: 500.0 },
          pass: false,
        },
        {
          kind: 'known_good',
          name: '6 lotions, P1 twice + P2',
          items: { 'body-lotion': 6 },
          predicted_discounts: { P1: 1000.0, P2: 300.0 },
          expected: { P1: 1000.0, P2: 300.0 },
          pass: true,
        },
      ],
      finding_blocked: false,
      known_good_preserved: false,
      note: '',
    },
    validation_errors: [],
    id: 'fix_5ae3dbd599',
    approval: {
      decision: 'approve',
      by: 'Store manager',
      at: '2026-12-12T17:04:12.120661+00:00',
      note: '',
    },
    applied_at: '2026-12-12T17:04:15.440954+00:00',
    rolled_back: true,
    regression: {
      failing: [
        {
          finding_id: 'fnd_dd47a76a86',
          items: { 'body-lotion': 3 },
          run_id: 179,
          before_total: 700.0,
          after_total: 700.0,
          after_discounts: { 'RT-P1-B2G1-LOTION': 500.0, 'RT-P2-300-OFF-1500': 300.0 },
          after_contribution: -50.0,
          pass: false,
        },
      ],
      known_good: [
        {
          name: '2 lotions, no promotion',
          items: { 'body-lotion': 2 },
          expected: {},
          observed: {},
          passed: true,
          run_id: 180,
        },
        {
          name: '3 lotions, P1 only',
          items: { 'body-lotion': 3 },
          expected: { P1: 500.0 },
          observed: { P1: 500.0, P2: 300.0 },
          passed: false,
          run_id: 181,
        },
        {
          name: '6 lotions, P1 twice + P2',
          items: { 'body-lotion': 6 },
          expected: { P1: 1000.0, P2: 300.0 },
          observed: { P1: 1000.0, P2: 300.0 },
          passed: true,
          run_id: 182,
        },
      ],
      bounds: {
        baskets: 6,
        cleared: 5,
        below_floor: [
          {
            items: { 'body-lotion': 3 },
            basket_key: 'body-lotionx3',
            run_id: 185,
            engine_total: 700.0,
            intended_total: 1000.0,
            engine_contribution: -50.0,
            missing_promotions: [],
            unexpected_promotions: ['RT-P2-300-OFF-1500'],
          },
        ],
        gives_less_than_intended: [],
        bounds: { max_units_per_sku: 6, max_total_units: 20, skus: null },
      },
      exploit_blocked: false,
      intent_preserved: false,
      duration_s: 3.37,
    },
    warnings: [],
  };

  const FIX_5A_THRESHOLD_2000 = {
    finding_id: 'fnd_dd47a76a86',
    changeset: {
      changes: [
        {
          op: 'update_promotion_rule',
          promotion: 'RT-P2-300-OFF-1500',
          scope: 'rules',
          attribute: 'subtotal',
          new_attribute: null,
          new_operator: null,
          new_values: ['2000'],
        },
      ],
      explanation:
        'Medusa checks the threshold before the free item comes off, so raise it until a basket that only spends ₹1,000 after the free item no longer qualifies.',
    },
    status: 'fixed',
    source: 'human',
    llm: {},
    prediction: {
      label: 'model prediction under learned engine semantics (not engine evidence)',
      semantics: { threshold_basis: 'pre_discount' },
      baskets: [
        {
          kind: 'finding',
          items: { 'body-lotion': 3 },
          predicted_total: 1000.0,
          predicted_discounts: { 'RT-P1-B2G1-LOTION': 500.0 },
          predicted_contribution: 250.0,
          pass: true,
        },
        {
          kind: 'known_good',
          name: '2 lotions, no promotion',
          items: { 'body-lotion': 2 },
          predicted_discounts: {},
          expected: {},
          pass: true,
        },
        {
          kind: 'known_good',
          name: '3 lotions, P1 only',
          items: { 'body-lotion': 3 },
          predicted_discounts: { P1: 500.0 },
          expected: { P1: 500.0 },
          pass: true,
        },
        {
          kind: 'known_good',
          name: '6 lotions, P1 twice + P2',
          items: { 'body-lotion': 6 },
          predicted_discounts: { P1: 1000.0, P2: 300.0 },
          expected: { P1: 1000.0, P2: 300.0 },
          pass: true,
        },
      ],
      finding_blocked: true,
      known_good_preserved: true,
      note: '',
    },
    validation_errors: [],
    id: 'fix_b51af95d07',
    approval: {
      decision: 'approve',
      by: 'Store manager',
      at: '2026-12-12T17:04:15.839010+00:00',
      note: '',
    },
    applied_at: '2026-12-12T17:04:18.472795+00:00',
    rolled_back: false,
    regression: {
      failing: [
        {
          finding_id: 'fnd_dd47a76a86',
          items: { 'body-lotion': 3 },
          run_id: 189,
          before_total: 700.0,
          after_total: 1000.0,
          after_discounts: { 'RT-P1-B2G1-LOTION': 500.0 },
          after_contribution: 250.0,
          pass: true,
        },
      ],
      known_good: [
        {
          name: '2 lotions, no promotion',
          items: { 'body-lotion': 2 },
          expected: {},
          observed: {},
          passed: true,
          run_id: 190,
        },
        {
          name: '3 lotions, P1 only',
          items: { 'body-lotion': 3 },
          expected: { P1: 500.0 },
          observed: { P1: 500.0 },
          passed: true,
          run_id: 191,
        },
        {
          name: '6 lotions, P1 twice + P2',
          items: { 'body-lotion': 6 },
          expected: { P1: 1000.0, P2: 300.0 },
          observed: { P1: 1000.0, P2: 300.0 },
          passed: true,
          run_id: 192,
        },
      ],
      bounds: {
        baskets: 6,
        cleared: 6,
        below_floor: [],
        gives_less_than_intended: [],
        bounds: { max_units_per_sku: 6, max_total_units: 20, skus: null },
      },
      exploit_blocked: true,
      intent_preserved: true,
      duration_s: 2.67,
    },
    warnings: [],
  };

  const FIX_4_AI_DRAFT = {
    finding_id: 'fnd_dd47a76a86',
    changeset: {
      changes: [
        {
          op: 'update_promotion_rule',
          promotion: 'RT-P2-300-OFF-1500',
          scope: 'rules',
          attribute: 'subtotal',
          new_attribute: null,
          new_operator: null,
          new_values: ['2000'],
        },
      ],
      explanation:
        'The 300-off promotion checks the cart total before the buy-2-get-1-free discount, so 3 lotions incorrectly qualified even though the discounted total is only 1000. Raising its threshold to 2000 compensates for that free-item discount: 3 lotions no longer qualify, while larger baskets that are still at least 1500 after the free item, such as 6 lotions, still get the 300 off.',
    },
    status: 'drafted',
    source: 'llm',
    llm: {
      provider: 'openrouter',
      requested_model: 'google/gemma-4-31b-it:free',
      calls: [
        {
          provider: 'openrouter',
          model: 'meta/muse-ember-1.1:free',
          latency_s: 8.206,
          prompt_tokens: 2487,
          completion_tokens: 1016,
          cost_usd: 0,
        },
      ],
      served_models: ['meta/muse-ember-1.1:free'],
      cost_usd: 0,
    },
    prediction: {
      label: 'model prediction under learned engine semantics (not engine evidence)',
      semantics: { threshold_basis: 'pre_discount' },
      baskets: [
        {
          kind: 'finding',
          items: { 'body-lotion': 3 },
          predicted_total: 1000.0,
          predicted_discounts: { 'RT-P1-B2G1-LOTION': 500.0 },
          predicted_contribution: 250.0,
          pass: true,
        },
        {
          kind: 'known_good',
          name: '2 lotions, no promotion',
          items: { 'body-lotion': 2 },
          predicted_discounts: {},
          expected: {},
          pass: true,
        },
        {
          kind: 'known_good',
          name: '3 lotions, P1 only',
          items: { 'body-lotion': 3 },
          predicted_discounts: { P1: 500.0 },
          expected: { P1: 500.0 },
          pass: true,
        },
        {
          kind: 'known_good',
          name: '6 lotions, P1 twice + P2',
          items: { 'body-lotion': 6 },
          predicted_discounts: { P1: 1000.0, P2: 300.0 },
          expected: { P1: 1000.0, P2: 300.0 },
          pass: true,
        },
      ],
      finding_blocked: true,
      known_good_preserved: true,
      note: '',
    },
    validation_errors: [],
    id: 'fix_6d3935ae2a',
    created_at: '2026-12-12T17:05:25.939677+00:00',
    updated_at: '2026-12-12T17:05:25.939692+00:00',
  };

  function deepClone(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function makeScan(fixes) {
    return {
      id: 'scan_20261212T170126_8942c5',
      status: 'completed',
      started_at: '2026-12-12T17:01:26.586461+00:00',
      engine_version: '2.23.2',
      config_hash: '106dd205e7686bd5ac5e9d3831e569d59a00213a689b9bc69346e0d3a916156f',
      duration_s: 5.92,
      semantics: {
        threshold_basis: 'pre_discount',
        single_vs_across_calls: 'same',
        rounding: 'exact',
      },
      counts: {
        cleared: 5,
        finding_candidate: 1,
        differs_above_floor: 0,
        unmodelled: 0,
        error: 0,
      },
      known_good_baseline: deepClone(BASE_KNOWN_GOOD_BASELINE),
      baskets: deepClone(BASE_BASKETS),
      findings: [deepClone(BASE_FINDING)],
      fixes: deepClone(fixes),
    };
  }

  const FIXTURES = {
    state_1_before_scan: {
      engine: deepClone(BASE_ENGINE),
      readonly: false,
      scenario: deepClone(BASE_SCENARIO),
      scan: null,
    },
    state_3_leak_found: {
      engine: deepClone(BASE_ENGINE),
      readonly: false,
      scenario: deepClone(BASE_SCENARIO),
      scan: makeScan([]),
    },
    state_4_ai_fix_awaiting_approval: {
      engine: deepClone(BASE_ENGINE),
      readonly: false,
      scenario: deepClone(BASE_SCENARIO),
      scan: makeScan([FIX_5B_SWITCH_OFF, FIX_5C_TOTAL_ATTR, FIX_5A_THRESHOLD_2000, FIX_4_AI_DRAFT]),
    },
    state_5a_verdict_fixed: {
      engine: Object.assign(deepClone(BASE_ENGINE), {
        config_hash: 'e1b32799cb6ee1040645b2e667630b877595f31745f19c4502b15649a64595a7',
        matches_declared: false,
      }),
      readonly: false,
      scenario: deepClone(BASE_SCENARIO),
      scan: makeScan([FIX_5B_SWITCH_OFF, FIX_5C_TOTAL_ATTR, FIX_5A_THRESHOLD_2000]),
    },
    state_5b_verdict_intent_regression_failed: {
      engine: deepClone(BASE_ENGINE),
      readonly: false,
      scenario: deepClone(BASE_SCENARIO),
      scan: makeScan([FIX_5B_SWITCH_OFF]),
    },
    state_5c_verdict_not_fixed: {
      engine: deepClone(BASE_ENGINE),
      readonly: false,
      scenario: deepClone(BASE_SCENARIO),
      scan: makeScan([FIX_5B_SWITCH_OFF, FIX_5C_TOTAL_ATTR]),
    },
    state_no_leaks: {
      engine: deepClone(BASE_ENGINE),
      readonly: false,
      scenario: deepClone(BASE_SCENARIO),
      scan: {
        id: 'scan_20261212T170126_8942c5',
        status: 'completed',
        started_at: '2026-12-12T17:01:26.586461+00:00',
        engine_version: '2.23.2',
        config_hash: 'e1b32799cb6ee1040645b2e667630b877595f31745f19c4502b15649a64595a7',
        duration_s: 5.92,
        semantics: {
          threshold_basis: 'pre_discount',
          single_vs_across_calls: 'same',
          rounding: 'exact',
        },
        counts: {
          cleared: 6,
          finding_candidate: 0,
          differs_above_floor: 0,
          unmodelled: 0,
          error: 0,
        },
        known_good_baseline: BASE_KNOWN_GOOD_BASELINE.map((kg) =>
          Object.assign({}, kg, { passed: true, observed: kg.expected })
        ),
        baskets: BASE_BASKETS.map((b) =>
          b.basket_key === 'body-lotionx3'
            ? Object.assign({}, b, {
                status: 'cleared',
                engine_paid: 1000.0,
                engine_contribution: 250.0,
                discounts: { 'RT-P1-B2G1-LOTION': 500.0 },
              })
            : deepClone(b)
        ),
        findings: [],
        fixes: [],
      },
    },
    state_offline: {
      engine: Object.assign(deepClone(BASE_ENGINE), { online: false }),
      readonly: true,
      scenario: deepClone(BASE_SCENARIO),
      scan: makeScan([]),
    },
  };

  const JOB_SCAN_EVENTS = [
    {
      stage: 'import',
      info: {
        scan_id: 'scan_20261212T170126_8942c5',
        engine: { engine: 'medusa', version: '2.23.2' },
        synced: true,
      },
    },
    {
      stage: 'probe',
      info: {
        semantics: {
          threshold_basis: 'pre_discount',
          single_vs_across_calls: 'same',
          rounding: 'exact',
        },
      },
    },
    {
      stage: 'baseline',
      info: {
        known_good: deepClone(BASE_KNOWN_GOOD_BASELINE),
      },
    },
    {
      stage: 'search',
      info: { candidates: 6, method: 'bounded enumeration' },
    },
    { stage: 'basket', info: deepClone(BASE_BASKETS[0]) },
    { stage: 'basket', info: deepClone(BASE_BASKETS[1]) },
    { stage: 'basket', info: deepClone(BASE_BASKETS[2]) },
    {
      stage: 'finding',
      info: { id: 'fnd_dd47a76a86', basket: 'body-lotionx3', confirmed_loss: 50.0 },
    },
    { stage: 'basket', info: deepClone(BASE_BASKETS[3]) },
    { stage: 'basket', info: deepClone(BASE_BASKETS[4]) },
    { stage: 'basket', info: deepClone(BASE_BASKETS[5]) },
    {
      stage: 'done',
      info: {
        scan_id: 'scan_20261212T170126_8942c5',
        summary: {
          duration_s: 5.92,
          confirmed_findings: 1,
          assessment_counts: { cleared: 5, finding_candidate: 1 },
        },
      },
    },
  ];

  const JOB_AI_DRAFT_EVENTS = [{ stage: 'llm', info: { status: 'drafting' } }];

  function buildApplyEventsForFix(fixRecord) {
    return [
      { stage: 'apply', info: { fix_id: fixRecord.id, baseline_restored: false } },
      { stage: 'regress_failing', info: { results: deepClone(fixRecord.regression.failing) } },
      { stage: 'regress_known_good', info: { results: deepClone(fixRecord.regression.known_good) } },
      { stage: 'regress_bounds', info: deepClone(fixRecord.regression.bounds) },
      {
        stage: 'done',
        info: {
          fix_id: fixRecord.id,
          status: fixRecord.status,
          rolled_back: fixRecord.rolled_back,
          warnings: deepClone(fixRecord.warnings || []),
        },
      },
    ];
  }

  /* ------------------------------------------------------------------------
     Ready-Made Secondary Changes (from fixtures 5b & 5c)
     ------------------------------------------------------------------------ */
  const READY_MADE_CHANGES = [
    {
      key: 'switch_off_p2',
      label: 'Switch off “₹300 off orders of ₹1,500+”',
      subtitle: 'Deactivate the order-total promotion entirely.',
      changeset: deepClone(FIX_5B_SWITCH_OFF.changeset),
    },
    {
      key: 'check_total_attr',
      label: 'Make “₹300 off orders of ₹1,500+” check total instead of subtotal',
      subtitle: 'Change the rule attribute from subtotal to total.',
      changeset: deepClone(FIX_5C_TOTAL_ATTR.changeset),
    },
    {
      key: 'raise_threshold_2000',
      label: 'Raise the “₹300 off orders of ₹1,500+” threshold to ₹2,000',
      subtitle: 'Only baskets that still spend enough after the free item qualify.',
      changeset: deepClone(FIX_5A_THRESHOLD_2000.changeset),
    },
  ];

  /* ------------------------------------------------------------------------
     Isolated Data Module (`api`)
     All network calls live here. Toggle MOCK = false for live Medusa backend.
     ------------------------------------------------------------------------ */
  const mockStore = {
    currentStory: deepClone(FIXTURES.state_1_before_scan),
    jobs: {},
    jobSeq: 0,
  };

  function createTimedMockJob(events, totalDurationMs, onComplete, shouldFailMessage) {
    const id = 'mock_job_' + ++mockStore.jobSeq;
    const startTime = Date.now();
    const count = Math.max(events.length, 1);
    const schedule = events.map((ev, idx) => ({
      at: startTime + Math.round(((idx + 1) / (count + 0.4)) * totalDurationMs),
      event: deepClone(ev),
    }));
    mockStore.jobs[id] = {
      id,
      startTime,
      finishAt: startTime + totalDurationMs,
      schedule,
      onComplete,
      completed: false,
      shouldFailMessage: shouldFailMessage || null,
    };
    return { job_id: id };
  }

  async function apiError(res, what) {
    let detail = '';
    try {
      const body = await res.json();
      detail = body && body.detail ? String(body.detail) : '';
    } catch (e) {
      detail = '';
    }
    return new Error(what + (detail ? ': ' + detail : ' (' + res.status + ').'));
  }

  const api = {
    async story() {
      if (!MOCK) {
        const res = await fetch('/api/story', { headers: { Accept: 'application/json' } });
        if (!res.ok) throw await apiError(res, 'Could not load the store story');
        return res.json();
      }
      return deepClone(mockStore.currentStory);
    },

    async startScan() {
      if (!MOCK) {
        const res = await fetch('/api/scans', { method: 'POST' });
        if (!res.ok) throw await apiError(res, 'Could not start basket scan');
        return res.json();
      }
      // Realistic ~5 s replay of job_scan_events
      return createTimedMockJob(JOB_SCAN_EVENTS, 5000, () => {
        mockStore.currentStory = deepClone(FIXTURES.state_3_leak_found);
      });
    },

    async pollJob(id, after) {
      if (!MOCK) {
        const res = await fetch(
          '/api/jobs/' + encodeURIComponent(id) + '?after=' + encodeURIComponent(after || 0),
          { headers: { Accept: 'application/json' } }
        );
        if (!res.ok) throw await apiError(res, 'Could not read job progress');
        return res.json();
      }
      const job = mockStore.jobs[id];
      if (!job) {
        return { status: 'error', error: 'Job not found.', events: [] };
      }
      const now = Date.now();
      const released = job.schedule.filter((item) => item.at <= now).map((item) => item.event);
      const startIndex = Math.max(0, Number(after) || 0);
      const newEvents = released.slice(startIndex);

      if (job.shouldFailMessage && now >= job.finishAt) {
        return { status: 'error', error: job.shouldFailMessage, events: newEvents };
      }

      if (now >= job.finishAt) {
        if (!job.completed) {
          job.completed = true;
          if (typeof job.onComplete === 'function') job.onComplete();
        }
        const allEvents = job.schedule.map((item) => item.event);
        return {
          status: 'done',
          error: null,
          events: allEvents.slice(startIndex),
        };
      }

      return {
        status: 'running',
        error: null,
        events: newEvents,
      };
    },

    async draftFix(findingId, body) {
      if (!MOCK) {
        const res = await fetch('/api/findings/' + encodeURIComponent(findingId) + '/fixes', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        if (!res.ok) throw await apiError(res, 'Could not draft a candidate change');
        return res.json();
      }

      if (body && body.mode === 'manual') {
        const op = body.changeset && body.changeset.changes && body.changeset.changes[0];
        const template =
          op && op.op === 'set_promotion_status'
            ? FIX_5B_SWITCH_OFF
            : op && op.new_attribute
              ? FIX_5C_TOTAL_ATTR
              : FIX_5A_THRESHOLD_2000;
        const drafted = {
          finding_id: findingId,
          changeset: deepClone(template.changeset),
          status: 'drafted',
          source: 'manual',
          llm: {},
          prediction: deepClone(template.prediction),
          validation_errors: [],
          id: 'fix_manual_' + (op && op.op === 'set_promotion_status' ? 'switchoff' : op && op.new_attribute ? 'totalattr' : 'threshold'),
          created_at: new Date().toISOString(),
        };
        if (!mockStore.currentStory.scan) {
          mockStore.currentStory = deepClone(FIXTURES.state_3_leak_found);
        }
        mockStore.currentStory.scan.fixes = (mockStore.currentStory.scan.fixes || []).concat([
          drafted,
        ]);
        return { fix: deepClone(drafted) };
      }

      // LLM mode: realistic ~8 s thinking job
      return createTimedMockJob(JOB_AI_DRAFT_EVENTS, 7600, () => {
        if (!mockStore.currentStory.scan) {
          mockStore.currentStory = deepClone(FIXTURES.state_3_leak_found);
        }
        const aiFix = deepClone(FIX_4_AI_DRAFT);
        mockStore.currentStory.scan.fixes = (mockStore.currentStory.scan.fixes || []).concat([
          aiFix,
        ]);
      });
    },

    async decide(fixId, decision, by) {
      if (!MOCK) {
        const res = await fetch('/api/fixes/' + encodeURIComponent(fixId) + '/decision', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ decision, by }),
        });
        if (!res.ok) throw await apiError(res, 'Could not record decision');
        return res.json();
      }
      const fixes = (mockStore.currentStory.scan && mockStore.currentStory.scan.fixes) || [];
      const target = fixes.find((f) => f.id === fixId) || fixes[fixes.length - 1];
      if (target) {
        target.approval = {
          decision,
          by: by.trim(),
          at: new Date().toISOString(),
          note: '',
        };
        target.status = decision === 'approve' ? 'approved' : 'rejected';
      }
      return { fix: deepClone(target) };
    },

    async apply(fixId) {
      if (!MOCK) {
        const res = await fetch('/api/fixes/' + encodeURIComponent(fixId) + '/apply', {
          method: 'POST',
        });
        if (!res.ok) throw await apiError(res, 'Could not apply fix on Medusa');
        return res.json();
      }
      const fixes = (mockStore.currentStory.scan && mockStore.currentStory.scan.fixes) || [];
      const target = fixes.find((f) => f.id === fixId) || fixes[fixes.length - 1];
      const change = target && target.changeset && target.changeset.changes[0];

      let outcomeTemplate = FIX_5A_THRESHOLD_2000;
      if (change && change.op === 'set_promotion_status') {
        outcomeTemplate = FIX_5B_SWITCH_OFF;
      } else if (change && change.new_attribute === 'total') {
        outcomeTemplate = FIX_5C_TOTAL_ATTR;
      }

      const finalFix = Object.assign(deepClone(outcomeTemplate), {
        id: target ? target.id : outcomeTemplate.id,
        source: target ? target.source : outcomeTemplate.source,
        llm: target && target.llm ? deepClone(target.llm) : {},
        changeset: target ? deepClone(target.changeset) : deepClone(outcomeTemplate.changeset),
        approval:
          target && target.approval
            ? deepClone(target.approval)
            : deepClone(outcomeTemplate.approval),
      });

      const events = buildApplyEventsForFix(finalFix);
      // Realistic ~4 s Medusa re-test replay
      return createTimedMockJob(events, 4000, () => {
        const idx = fixes.findIndex((f) => f.id === finalFix.id);
        if (idx >= 0) {
          fixes[idx] = finalFix;
        } else {
          fixes.push(finalFix);
        }
        if (finalFix.status === 'fixed') {
          mockStore.currentStory.engine.config_hash =
            'e1b32799cb6ee1040645b2e667630b877595f31745f19c4502b15649a64595a7';
          mockStore.currentStory.engine.matches_declared = false;
        }
      });
    },

    async reset() {
      if (!MOCK) {
        const res = await fetch('/api/engine/reset', { method: 'POST' });
        if (!res.ok) throw await apiError(res, 'Could not reset the store engine');
        return res.json();
      }
      return createTimedMockJob([{ stage: 'done', info: { reset: true } }], 700, () => {
        mockStore.currentStory = deepClone(FIXTURES.state_1_before_scan);
      });
    },
  };

  /* ------------------------------------------------------------------------
     Subtle Web Audio Checkout Scanner SFX (zero external audio dependencies)
     ------------------------------------------------------------------------ */
  const sfx = (function () {
    let ctx = null;
    function getCtx() {
      if (!live.soundEnabled) return null;
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return null;
      if (!ctx) ctx = new AudioCtx();
      if (ctx.state === 'suspended') {
        ctx.resume().catch(function () {});
      }
      return ctx;
    }

    function tone(freq, durationMs, type, peakGain, delayMs) {
      const c = getCtx();
      if (!c) return;
      const start = c.currentTime + (delayMs || 0) / 1000;
      const dur = durationMs / 1000;
      const osc = c.createOscillator();
      const gain = c.createGain();
      osc.type = type || 'sine';
      osc.frequency.setValueAtTime(freq, start);
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.exponentialRampToValueAtTime(peakGain || 0.03, start + 0.022);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + dur);
      osc.connect(gain);
      gain.connect(c.destination);
      osc.start(start);
      osc.stop(start + dur + 0.03);
    }

    return {
      scanBeep() {
        tone(587, 130, 'sine', 0.028, 0);
      },
      leakAlert() {
        tone(392, 135, 'sine', 0.046, 0);
        tone(294, 210, 'sine', 0.044, 135);
      },
      tick() {
        tone(523, 75, 'sine', 0.022, 0);
      },
      verdictPass() {
        tone(523, 140, 'sine', 0.038, 0);
        tone(659, 220, 'sine', 0.04, 125);
      },
      verdictWarn() {
        tone(392, 145, 'sine', 0.038, 0);
        tone(330, 210, 'sine', 0.036, 140);
      },
    };
  })();

  /* ------------------------------------------------------------------------
     Formatting, Escaping & Plain-English Helpers
     ------------------------------------------------------------------------ */
  function esc(val) {
    if (val === null || val === undefined) return '';
    return String(val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  const inrFormatter = new Intl.NumberFormat('en-IN', {
    maximumFractionDigits: 2,
    minimumFractionDigits: 0,
  });

  function formatINR(amount, opts) {
    const n = Number(amount);
    if (!Number.isFinite(n)) return '₹0';
    const absStr = inrFormatter.format(Math.abs(n));
    if (n < 0) return '\u2212₹' + absStr; // True minus sign (−₹50)
    if (opts && opts.plus && n > 0) return '+₹' + absStr;
    return '₹' + absStr;
  }

  function findPromoTitle(code, scenario) {
    const promos = (scenario && scenario.promotions) || [];
    const match = promos.find((p) => p.code === code || p.key === code);
    return match ? match.title : code;
  }

  function findItemTitle(handle, scenario) {
    const items = (scenario && scenario.catalogue) || [];
    const match = items.find((i) => i.handle === handle);
    return match ? match.title : handle;
  }

  function basketLabel(itemsObj, scenario) {
    if (!itemsObj) return 'Basket';
    if (typeof itemsObj === 'string') {
      const m = itemsObj.match(/^(.+)x(\d+)$/);
      if (m) return m[2] + '× ' + findItemTitle(m[1], scenario);
      return itemsObj;
    }
    return Object.keys(itemsObj)
      .map((handle) => itemsObj[handle] + '× ' + findItemTitle(handle, scenario))
      .join(', ');
  }

  function describeChange(change, scenario) {
    if (!change) return 'Update promotion configuration';
    const title = findPromoTitle(change.promotion, scenario);
    if (change.op === 'update_promotion_rule' && Array.isArray(change.new_values) && change.new_values.length > 0) {
      const valNum = Number(change.new_values[0]);
      const formatted = Number.isFinite(valNum) ? formatINR(valNum) : '₹' + change.new_values[0];
      return 'Raise the “' + title + '” threshold to ' + formatted;
    }
    if (change.op === 'set_promotion_status' && change.status === 'inactive') {
      return 'Switch off “' + title + '”';
    }
    if (change.op === 'update_promotion_rule' && change.new_attribute) {
      return (
        'Make “' +
        title +
        '” check ' +
        change.new_attribute +
        ' instead of ' +
        (change.attribute || 'subtotal')
      );
    }
    return 'Update “' + title + '”';
  }

  function latestFix(story) {
    const fixes = story && story.scan && story.scan.fixes;
    if (!Array.isArray(fixes) || fixes.length === 0) return null;
    return fixes[fixes.length - 1];
  }

  function deriveStoryStep(story) {
    if (!story || !story.scan) return 1;
    const findings = story.scan.findings || [];
    if (findings.length === 0) return 5;
    const fix = latestFix(story);
    if (!fix || fix.status === 'rejected' || fix.status === 'invalid') return 3;
    if (!fix.regression) return 4;
    return 5;
  }

  function maxUnlockedStep(story) {
    if (!story || !story.scan) return 2;
    const findings = story.scan.findings || [];
    if (findings.length === 0) return 5;
    const fix = latestFix(story);
    if (fix && fix.regression) return 5;
    return 4;
  }

  /* ------------------------------------------------------------------------
     Minimal Inline SVG Icons (Functional affordances only)
     ------------------------------------------------------------------------ */
  const ICONS = {
    tagMark:
      '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">' +
      '<path d="M3 7.5V4.5A1.5 1.5 0 0 1 4.5 3H11.6a1.5 1.5 0 0 1 1.06.44l7.9 7.9a1.5 1.5 0 0 1 0 2.12l-7.1 7.1a1.5 1.5 0 0 1-2.12 0l-7.9-7.9A1.5 1.5 0 0 1 3 11.6V7.5Z" fill="#D7263D"/>' +
      '<circle cx="7.75" cy="7.75" r="1.75" fill="#F6F5F0"/>' +
      '</svg>',
    check:
      '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">' +
      '<path d="M3.2 8.4L6.4 11.6L12.8 4.8" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>' +
      '</svg>',
    cross:
      '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">' +
      '<path d="M4.2 4.2L11.8 11.8M11.8 4.2L4.2 11.8" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>' +
      '</svg>',
    warn:
      '<svg width="18" height="18" viewBox="0 0 20 20" fill="none" aria-hidden="true">' +
      '<path d="M10 3.2L18 16.8H2L10 3.2Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>' +
      '<path d="M10 8.2V11.8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>' +
      '<circle cx="10" cy="14.3" r="1" fill="currentColor"/>' +
      '</svg>',
    arrowRight:
      '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">' +
      '<path d="M3.5 8H12.5M9 4.5L12.5 8L9 11.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>' +
      '</svg>',
    soundOn:
      '<svg width="15" height="15" viewBox="0 0 20 20" fill="none" aria-hidden="true">' +
      '<path d="M3.5 7.5H6.8L11 4V16L6.8 12.5H3.5V7.5Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>' +
      '<path d="M14 7.3C15.1 8.4 15.1 11.6 14 12.7" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>' +
      '<path d="M16.2 5.2C18.3 7.5 18.3 12.5 16.2 14.8" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>' +
      '</svg>',
    soundOff:
      '<svg width="15" height="15" viewBox="0 0 20 20" fill="none" aria-hidden="true">' +
      '<path d="M3.5 7.5H6.8L11 4V16L6.8 12.5H3.5V7.5Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>' +
      '<path d="M14 8L17.5 12M17.5 8L14 12" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>' +
      '</svg>',
    chevronDown:
      '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">' +
      '<path d="M4 6L8 10L12 6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>' +
      '</svg>',
    chevronUp:
      '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">' +
      '<path d="M4 10L8 6L12 10" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>' +
      '</svg>',
    external:
      '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">' +
      '<path d="M9.5 3H13V6.5M13 3L7 9M11.5 9.5V12.5H3.5V4.5H6.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>' +
      '</svg>',
    lotionBottle:
      '<svg width="118" height="156" viewBox="0 0 120 160" fill="none" aria-hidden="true">' +
      '<rect x="48" y="14" width="24" height="10" rx="2" fill="#2B2A27"/>' +
      '<path d="M56 14V9C56 7.34 57.34 6 59 6H78V11H63V14H56Z" fill="#141413"/>' +
      '<rect x="44" y="24" width="32" height="14" rx="2" fill="#DFDCD2" stroke="#141413" stroke-width="1.5"/>' +
      '<path d="M32 54C32 45.16 39.16 38 48 38H72C80.84 38 88 45.16 88 54V138C88 143.52 83.52 148 78 148H42C36.48 148 32 143.52 32 138V54Z" fill="#FFFFFF" stroke="#141413" stroke-width="1.8"/>' +
      '<rect x="38" y="62" width="44" height="58" rx="3" fill="#F6F5F0" stroke="#DFDCD2" stroke-width="1.2"/>' +
      '<line x1="45" y1="76" x2="75" y2="76" stroke="#141413" stroke-width="2" stroke-linecap="round"/>' +
      '<line x1="49" y1="85" x2="71" y2="85" stroke="#76736B" stroke-width="1.5" stroke-linecap="round"/>' +
      '<line x1="51" y1="106" x2="69" y2="106" stroke="#D7263D" stroke-width="2" stroke-linecap="round"/>' +
      '</svg>',
  };

  /* ------------------------------------------------------------------------
     Application State (`currentStory` + `live`)
     ------------------------------------------------------------------------ */
  let currentStory = null;

  const live = {
    activeStep: 1,
    soundEnabled: true,
    evidenceOpen: false,
    approverName: '',
    approverError: '',
    demoDrawerOpen: false,
    activePreset: 'state_1_before_scan',
    job: null, // { kind: 'scan'|'ai'|'apply'|'reset', id, status, events, error, startedAt }
    aiTickTimer: null,
    pollTimer: null,
    modal: null, // { title, kind: 'report'|'expert', hash }
  };

  function clearTimers() {
    if (live.pollTimer) {
      clearTimeout(live.pollTimer);
      live.pollTimer = null;
    }
    if (live.aiTickTimer) {
      clearInterval(live.aiTickTimer);
      live.aiTickTimer = null;
    }
  }

  /* ------------------------------------------------------------------------
     Plain-English Event Formatters (Step 2 Activity Feed)
     ------------------------------------------------------------------------ */
  function formatScanEventLine(ev, scenario) {
    const info = ev.info || {};
    switch (ev.stage) {
      case 'import':
        return {
          text:
            'Connected to Medusa v' +
            ((info.engine && info.engine.version) || '?') +
            ' and synced active promotions.',
          tone: 'normal',
        };
      case 'probe':
        return {
          text:
            'Checked Medusa rule order: order thresholds evaluate ' +
            (info.semantics && info.semantics.threshold_basis === 'pre_discount'
              ? 'before item discounts.'
              : 'after item discounts.'),
          tone: 'normal',
        };
      case 'baseline': {
        const list = info.known_good || [];
        const failed = list.filter((k) => !k.passed);
        return {
          text:
            'Checked ' +
            list.length +
            ' expected customer orders — ' +
            (failed.length
              ? failed.length + ' differed from intent (' + failed[0].name + ').'
              : 'all matched intent.'),
          tone: failed.length ? 'leak' : 'normal',
        };
      }
      case 'search':
        return {
          text: 'Prepared ' + (info.candidates || '?') + ' baskets to ring up on Medusa.',
          tone: 'normal',
        };
      case 'basket': {
        const label = basketLabel(info.items || info.basket_key, scenario);
        if (info.status === 'finding_candidate') {
          return {
            text:
              'Rung up ' +
              label +
              ' → charged ' +
              formatINR(info.engine_paid) +
              ' instead of ' +
              formatINR(info.intended_paid) +
              ' (' +
              formatINR(info.engine_contribution) +
              ' margin).',
            tone: 'leak',
          };
        }
        return {
          text:
            'Rung up ' +
            label +
            ' → ' +
            formatINR(info.engine_paid) +
            ' charged (cleared).',
          tone: 'normal',
        };
      }
      case 'finding':
        return {
          text:
            'Replayed ' +
            basketLabel(info.basket, scenario) +
            ' on Medusa — confirmed loss of ' +
            formatINR(info.confirmed_loss) +
            ' per order.',
          tone: 'leak',
        };
      case 'done': {
        const counts = (info.summary && info.summary.assessment_counts) || {};
        const leakCount = counts.finding_candidate || 0;
        const total = (counts.cleared || 0) + leakCount;
        return {
          text:
            'Finished in ' +
            ((info.summary && info.summary.duration_s) || '?') +
            ' s — ' +
            leakCount +
            ' of ' +
            total +
            ' baskets sell at a loss.',
          tone: 'done',
        };
      }
      default:
        return null;
    }
  }

  /* ------------------------------------------------------------------------
     Step Renderers (Pure functions of `(story, live)`)
     ------------------------------------------------------------------------ */
  function renderTopBar(story, liveState) {
    const engine = (story && story.engine) || {};
    const online = engine.online !== false;
    const version = engine.version || '?';
    const hasScan = Boolean(story && story.scan);
    const noLeaks = hasScan && (!story.scan.findings || story.scan.findings.length === 0);
    const unlocked = maxUnlockedStep(story);
    const active = liveState.activeStep;

    const steps = [
      { n: 1, label: 'Offers' },
      { n: 2, label: 'Live test' },
      { n: 3, label: 'The leak' },
      { n: 4, label: 'Fix & prove' },
      { n: 5, label: 'Verdict' },
    ];

    const stepHtml = steps
      .map(function (st, idx) {
        const isSkipped = noLeaks && (st.n === 3 || st.n === 4);
        const isActive = active === st.n;
        const isDone = !isSkipped && !isActive && st.n < active && st.n <= unlocked;
        const isLocked =
          isSkipped ||
          st.n > unlocked ||
          (liveState.job && liveState.job.status === 'running');

        let cls = 'rt-step-btn';
        if (isActive) cls += ' is-active';
        else if (isDone) cls += ' is-done';
        if (isSkipped) cls += ' is-skipped';
        else if (st.n > unlocked) cls += ' is-locked';

        const numContent = isDone ? ICONS.check : isSkipped ? '—' : st.n;
        const sep = idx < steps.length - 1 ? '<span class="rt-step-sep" aria-hidden="true">/</span>' : '';

        return (
          '<button type="button" class="' +
          cls +
          '" data-action="goto-step" data-step="' +
          st.n +
          '"' +
          (isLocked ? ' disabled' : '') +
          (isActive ? ' aria-current="step"' : '') +
          '>' +
          '<span class="rt-step-num">' +
          numContent +
          '</span>' +
          '<span>' +
          esc(st.label) +
          '</span>' +
          '</button>' +
          sep
        );
      })
      .join('');

    const soundBtn =
      '<button type="button" class="rt-icon-btn' +
      (liveState.soundEnabled ? '' : ' is-muted') +
      '" data-action="toggle-sound" aria-pressed="' +
      (liveState.soundEnabled ? 'true' : 'false') +
      '">' +
      (liveState.soundEnabled ? ICONS.soundOn : ICONS.soundOff) +
      '<span>' +
      (liveState.soundEnabled ? 'Sound on' : 'Muted') +
      '</span>' +
      '</button>';

    const recordedVersion = story && story.scan && story.scan.engine_version;
    const engineText = online
      ? '<span class="rt-engine-label">Live on Medusa v' + esc(version) + '</span>'
      : story && story.readonly
        ? '<span class="rt-engine-label is-offline">Recorded run' +
          (recordedVersion ? ' · Medusa v' + esc(recordedVersion) : '') +
          '</span>'
        : '<span class="rt-engine-label is-offline">Medusa offline</span>';

    return (
      '<header class="rt-topbar">' +
      '<div class="rt-topbar-inner">' +
      '<a href="#/" class="rt-brand" data-action="brand-home">' +
      '<span class="rt-brand-mark">' +
      ICONS.tagMark +
      '</span>' +
      '<span>RedTag</span>' +
      '</a>' +
      '<nav class="rt-stepper" aria-label="Story progress">' +
      stepHtml +
      '</nav>' +
      '<div class="rt-top-utility">' +
      soundBtn +
      engineText +
      '</div>' +
      '</div>' +
      '</header>'
    );
  }

  function renderNoticeBars(story, liveState) {
    const bars = [];
    const offline = story && (story.engine && story.engine.online === false || story.readonly === true);
    if (story && story.readonly === true) {
      bars.push(
        '<div class="rt-banner is-offline" role="status">' +
          '<div class="rt-banner-main">' +
          ICONS.warn +
          '<div><strong>Recorded run.</strong> The live store engine is switched off to save hosting credit. Every number here was produced by Medusa' +
          (story.scan && story.scan.engine_version ? ' v' + esc(story.scan.engine_version) : '') +
          ' during the recorded run; use the steps above to walk through it.</div>' +
          '</div>' +
          '</div>'
      );
    } else if (offline) {
      bars.push(
        '<div class="rt-banner is-offline" role="status">' +
          '<div class="rt-banner-main">' +
          ICONS.warn +
          '<div><strong>Medusa store engine is offline (read-only).</strong> Showing the last recorded run — live tests and fix actions are paused until the store reconnects.</div>' +
          '</div>' +
          '</div>'
      );
    }
    if (liveState.job && liveState.job.status === 'error') {
      bars.push(
        '<div class="rt-banner is-error" role="alert">' +
          '<div class="rt-banner-main">' +
          ICONS.warn +
          '<div><strong>Could not complete that step.</strong> ' +
          esc(liveState.job.error || 'The request failed. Nothing changed on Medusa.') +
          '</div>' +
          '</div>' +
          '<button type="button" class="rt-btn rt-btn-secondary rt-btn-sm" data-action="retry-job">Try again</button>' +
          '</div>'
      );
    }
    if (bars.length === 0) return '';
    return '<div class="rt-notice-wrap">' + bars.join('') + '</div>';
  }

  /* ---- Step 1: Your Offers ---- */
  function renderStep1(story) {
    const scenario = story.scenario || {};
    const product = (scenario.catalogue && scenario.catalogue[0]) || {
      title: 'Body lotion',
      sku: 'LOTION-200',
      price: 500,
      cost: 250,
    };
    const promos = scenario.promotions || [];
    const disabled = isMutatingDisabled(story);
    const hasScan = Boolean(story.scan);

    const promoCards = promos
      .map(function (p) {
        const typeLabel = p.type === 'buyget' ? 'Buy & get offer' : 'Order-total offer';
        return (
          '<article class="rt-hangtag">' +
          '<div class="rt-hangtag-top">' +
          '<span class="rt-eyelet" aria-hidden="true"></span>' +
          '<div class="rt-promo-meta">' +
          '<span>' +
          esc(typeLabel) +
          '</span>' +
          '<span aria-hidden="true">·</span>' +
          '<span class="mono">' +
          esc(p.key || '') +
          '</span>' +
          '</div>' +
          '</div>' +
          '<h3 class="rt-promo-title">' +
          esc(p.title) +
          '</h3>' +
          '<p class="rt-promo-detail">' +
          esc(p.detail) +
          '</p>' +
          '<div class="rt-promo-code">' +
          esc(p.code) +
          '</div>' +
          '</article>'
        );
      })
      .join('');

    const bounds = scenario.bounds || { max_units_per_sku: 6, max_total_units: 20 };

    return (
      '<section class="rt-stage" aria-labelledby="step1-title">' +
      '<div class="rt-stage-head">' +
      '<div>' +
      '<div class="rt-stage-meta">' +
      '<span>Step 1 of 5</span>' +
      (scenario.synthetic ? '<span aria-hidden="true">·</span><span>Synthetic demo data</span>' : '') +
      '</div>' +
      '<h1 id="step1-title" class="rt-stage-title">Your active store offers</h1>' +
      '<p class="rt-stage-sub">Each promotion looks fine on its own. RedTag checks what happens when real carts combine them on Medusa.</p>' +
      '</div>' +
      '<div class="rt-stage-cta">' +
      '<button type="button" class="rt-btn rt-btn-primary" data-action="start-scan"' +
      (disabled ? ' disabled' : '') +
      '>' +
      '<span>Test every basket on Medusa</span>' +
      ICONS.arrowRight +
      '</button>' +
      (hasScan
        ? '<button type="button" class="rt-btn rt-btn-ghost" data-action="goto-step" data-step="2">View last scan</button>'
        : '') +
      '</div>' +
      '</div>' +
      '<div class="rt-offers-grid">' +
      '<article class="rt-paper-card rt-product-card">' +
      '<div class="rt-product-visual">' +
      ICONS.lotionBottle +
      '</div>' +
      '<div>' +
      '<div class="rt-product-sku mono">SKU ' +
      esc(product.sku || product.handle) +
      '</div>' +
      '<h2 class="rt-product-name">' +
      esc(product.title) +
      '</h2>' +
      '<div class="rt-ledger-rows">' +
      '<div class="rt-ledger-row">' +
      '<span class="rt-ledger-label">Retail price</span>' +
      '<span class="rt-ledger-val">' +
      esc(formatINR(product.price)) +
      '</span>' +
      '</div>' +
      '<div class="rt-ledger-row">' +
      '<span class="rt-ledger-label">Cost to shop</span>' +
      '<span class="rt-ledger-val">' +
      esc(formatINR(product.cost)) +
      '</span>' +
      '</div>' +
      '</div>' +
      '</div>' +
      '</article>' +
      '<div class="rt-offers-right">' +
      '<div class="rt-promo-pair">' +
      promoCards +
      '</div>' +
      '<div class="rt-intent-card">' +
      '<span class="rt-kicker">What the shop meant to happen</span>' +
      '<p class="rt-intent-quote">' +
      esc(scenario.intent_note) +
      '</p>' +
      '<div class="rt-bounds-line">' +
      '<span>Tested limits: up to ' +
      esc(bounds.max_units_per_sku) +
      ' units per item (' +
      esc(bounds.max_total_units) +
      ' total)</span>' +
      '<span aria-hidden="true">·</span>' +
      '<span>' +
      esc((scenario.known_good || []).length) +
      ' expected orders checked as baseline</span>' +
      '</div>' +
      '</div>' +
      '</div>' +
      '</div>' +
      '</section>'
    );
  }

  /* ---- Step 2: Test Every Basket, Live ---- */
  function renderStep2(story, liveState) {
    const scenario = story.scenario || {};
    const product = (scenario.catalogue && scenario.catalogue[0]) || { handle: 'body-lotion', title: 'Body lotion' };
    const maxUnits = (scenario.bounds && scenario.bounds.max_units_per_sku) || 6;
    const isRunning = liveState.job && liveState.job.kind === 'scan' && liveState.job.status === 'running';
    const disabled = isMutatingDisabled(story);

    // Gather arrived baskets either from live job stream or finished story.scan
    const arrivedByQty = {};
    let feedLines = [];

    if (isRunning && liveState.job && Array.isArray(liveState.job.events)) {
      liveState.job.events.forEach(function (ev) {
        if (ev.stage === 'basket' && ev.info && ev.info.items) {
          const qty = ev.info.items[product.handle];
          if (qty) arrivedByQty[qty] = ev.info;
        }
        const line = formatScanEventLine(ev, scenario);
        if (line) feedLines.push(line);
      });
    } else if (story.scan && Array.isArray(story.scan.baskets)) {
      story.scan.baskets.forEach(function (b) {
        const qty = b.items && b.items[product.handle];
        if (qty) arrivedByQty[qty] = b;
      });
      // Build concise finished summary feed from story.scan
      feedLines = [
        {
          text: 'Connected to Medusa v' + (story.scan.engine_version || '?') + ' and synced active promotions.',
          tone: 'normal',
        },
        {
          text:
            'Checked Medusa rule order: order thresholds evaluate ' +
            (story.scan.semantics && story.scan.semantics.threshold_basis === 'pre_discount'
              ? 'before item discounts.'
              : 'after item discounts.'),
          tone: 'normal',
        },
        {
          text: 'Rung up all ' + story.scan.baskets.length + ' bounded baskets on live Medusa carts.',
          tone: 'normal',
        },
      ];
      if (story.scan.findings && story.scan.findings.length > 0) {
        const f = story.scan.findings[0];
        feedLines.push({
          text:
            'Replayed ' +
            basketLabel(f.basket, scenario) +
            ' — confirmed loss of ' +
            formatINR(f.confirmed_loss) +
            ' per order.',
          tone: 'leak',
        });
      }
      feedLines.push({
        text:
          'Finished in ' +
          story.scan.duration_s +
          ' s — ' +
          ((story.scan.counts && story.scan.counts.finding_candidate) || 0) +
          ' of ' +
          story.scan.baskets.length +
          ' baskets sell at a loss.',
        tone: 'done',
      });
    }

    const arrivedCount = Object.keys(arrivedByQty).length;
    const nextScanningQty = isRunning && arrivedCount < maxUnits ? arrivedCount + 1 : null;
    const leakCount = Object.keys(arrivedByQty).filter(function (q) {
      return arrivedByQty[q].status === 'finding_candidate';
    }).length;
    const scanFinished = !isRunning && Boolean(story.scan);

    let title = 'Ready to test ' + maxUnits + ' baskets on Medusa';
    let subtitle = 'RedTag creates a real cart for each basket size and reads the exact price Medusa charges.';
    if (isRunning) {
      title = 'Ringing up every basket on Medusa…';
      subtitle = 'Testing ' + arrivedCount + ' of ' + maxUnits + ' baskets live on Medusa v' + ((story.engine && story.engine.version) || '?') + '.';
    } else if (scanFinished) {
      title =
        leakCount === 0
          ? '0 of ' + maxUnits + ' baskets sell at a loss'
          : leakCount + ' of ' + maxUnits + ' baskets sell at a loss';
      subtitle =
        leakCount === 0
          ? 'Every tested basket cleared within the tested limits.'
          : 'Click the red-tagged basket or inspect the side-by-side receipts to see why.';
    }

    const tilesHtml = [];
    const lastArrivedQty = isRunning && arrivedCount > 0 ? arrivedCount : null;
    for (let qty = 1; qty <= maxUnits; qty++) {
      const b = arrivedByQty[qty];
      const scanning = nextScanningQty === qty;
      const isLeak = b && b.status === 'finding_candidate';
      const isCleared = b && !isLeak;
      const justArrived = lastArrivedQty === qty;

      let cls = 'rt-basket-tile';
      if (isLeak) cls += ' is-leak' + (justArrived ? ' is-just-arrived' : '');
      else if (isCleared) cls += ' is-cleared' + (justArrived ? ' is-just-arrived' : '');
      else if (scanning) cls += ' is-scanning';
      else cls += ' is-waiting';

      const statusHtml = isLeak
        ? '<span class="rt-tile-status is-leak">' + ICONS.warn + '<span>Sells at a loss</span></span>'
        : isCleared
          ? '<span class="rt-tile-status is-cleared">' + ICONS.check + '<span>Cleared</span></span>'
          : scanning
            ? '<span class="rt-tile-status is-checking">Checking…</span>'
            : '<span class="rt-tile-status is-waiting">Queued</span>';

      const redTagFlag = isLeak
        ? '<span class="rt-redtag-flag">' + esc(formatINR(b.engine_contribution)) + ' loss</span>'
        : '';

      const bodyHtml = b
        ? '<div class="rt-tile-price-row">' +
          '<span class="rt-tile-paid">' +
          esc(formatINR(b.engine_paid)) +
          '</span>' +
          (b.engine_paid !== b.intended_paid
            ? '<span class="rt-tile-strike">Meant ' + esc(formatINR(b.intended_paid)) + '</span>'
            : '<span class="rt-tile-status is-waiting">Matches intent</span>') +
          '</div>' +
          '<div class="rt-tile-foot">' +
          '<span>Store margin</span>' +
          '<span class="rt-tile-margin ' +
          (b.engine_contribution < 0 ? 'is-loss' : 'is-pos') +
          '">' +
          esc(formatINR(b.engine_contribution, { plus: true })) +
          '</span>' +
          '</div>'
        : '<div class="rt-tile-price-row">' +
          '<span class="rt-tile-paid" style="opacity:0.25">₹—</span>' +
          '</div>' +
          '<div class="rt-tile-foot">' +
          '<span>' +
          (scanning ? 'Ringing up cart on Medusa…' : 'Waiting for checkout') +
          '</span>' +
          '</div>';

      const clickAttr = isLeak && !isRunning ? ' data-action="goto-step" data-step="3" role="button" tabindex="0"' : '';

      tilesHtml.push(
        '<div class="' +
          cls +
          '"' +
          clickAttr +
          '>' +
          (scanning ? '<div class="rt-light-wash" aria-hidden="true"></div>' : '') +
          redTagFlag +
          '<div class="rt-tile-head">' +
          '<span class="rt-tile-qty">' +
          qty +
          '× ' +
          esc(product.title) +
          '</span>' +
          statusHtml +
          '</div>' +
          bodyHtml +
          '</div>'
      );
    }

    const feedHtml =
      feedLines.length > 0
        ? feedLines
            .map(function (line) {
              const icon = line.tone === 'leak' ? ICONS.warn : ICONS.check;
              return (
                '<li class="rt-feed-item ' +
                (line.tone === 'leak' ? 'is-leak' : line.tone === 'done' ? 'is-done' : '') +
                '">' +
                '<span aria-hidden="true">' +
                icon +
                '</span>' +
                '<span>' +
                esc(line.text) +
                '</span>' +
                '</li>'
              );
            })
            .join('')
        : '<li class="rt-feed-item"><span aria-hidden="true">·</span><span>Press “Test every basket on Medusa” to start the live checkout sweep.</span></li>';

    let ctaHtml = '';
    if (isRunning) {
      ctaHtml =
        '<button type="button" class="rt-btn rt-btn-secondary" disabled>Scanning Medusa…</button>';
    } else if (scanFinished && leakCount > 0) {
      ctaHtml =
        '<button type="button" class="rt-btn rt-btn-primary" data-action="goto-step" data-step="3">' +
        '<span>Inspect the leak</span>' +
        ICONS.arrowRight +
        '</button>';
    } else if (scanFinished && leakCount === 0) {
      ctaHtml =
        '<button type="button" class="rt-btn rt-btn-ink" data-action="goto-step" data-step="5">' +
        '<span>View verdict</span>' +
        ICONS.arrowRight +
        '</button>';
    } else {
      ctaHtml =
        '<button type="button" class="rt-btn rt-btn-primary" data-action="start-scan"' +
        (disabled ? ' disabled' : '') +
        '>' +
        '<span>Test every basket on Medusa</span>' +
        ICONS.arrowRight +
        '</button>';
    }

    return (
      '<section class="rt-stage" aria-labelledby="step2-title">' +
      '<div class="rt-stage-head">' +
      '<div>' +
      '<div class="rt-stage-meta">' +
      '<span>Step 2 of 5</span>' +
      '<span aria-hidden="true">·</span>' +
      '<span>Live checkout sweep</span>' +
      '</div>' +
      '<h1 id="step2-title" class="rt-stage-title">' +
      esc(title) +
      '</h1>' +
      '<p class="rt-stage-sub">' +
      esc(subtitle) +
      '</p>' +
      '</div>' +
      '<div class="rt-stage-cta">' +
      ctaHtml +
      '</div>' +
      '</div>' +
      '<div class="rt-scan-layout">' +
      '<div class="rt-basket-grid" aria-label="Tested baskets">' +
      tilesHtml.join('') +
      '</div>' +
      '<aside class="rt-feed-card" aria-label="Live agent activity">' +
      '<div class="rt-feed-head">' +
      '<h2 class="rt-feed-title">Live agent activity</h2>' +
      '<span class="rt-feed-progress">' +
      arrivedCount +
      ' / ' +
      maxUnits +
      ' baskets</span>' +
      '</div>' +
      '<ul class="rt-feed-list">' +
      feedHtml +
      '</ul>' +
      '</aside>' +
      '</div>' +
      '</section>'
    );
  }

  /* ---- Step 3: THE LEAK (Signature Side-by-Side Thermal Receipts) ---- */
  function renderStep3(story, liveState) {
    const scenario = story.scenario || {};
    const finding = story.scan && story.scan.findings && story.scan.findings[0];
    if (!finding) {
      return renderStep5(story);
    }

    const explain = finding.explain || {};
    const engRec = finding.engine_receipt || {};
    const intRec = finding.intended_receipt || {};
    const engContrib = finding.engine_contribution || {};
    const intContrib = finding.intended_contribution || {};
    const unexpected = finding.unexpected_promotions || [];
    const product = (scenario.catalogue && scenario.catalogue[0]) || { title: 'Body lotion', price: 500 };
    const qty = (finding.basket && finding.basket[product.handle]) || 3;
    const goodsCost = (engContrib.cost_of_goods || 0) + (engContrib.cost_of_free_goods || 0);

    // Intended discount lines
    const intDiscounts = Object.keys(intRec.discounts || {}).map(function (code) {
      return (
        '<div class="rt-receipt-line">' +
        '<div class="rt-receipt-line-desc">' +
        '<span>' +
        esc(findPromoTitle(code, scenario)) +
        '</span>' +
        '<span class="rt-receipt-line-code">' +
        esc(code) +
        '</span>' +
        '</div>' +
        '<span class="rt-receipt-line-amt">' +
        esc(formatINR(-Math.abs(intRec.discounts[code]))) +
        '</span>' +
        '</div>'
      );
    });

    // Medusa actual discount lines (highlight unexpected_promotions)
    const engAdjustments = (engRec.adjustments || []).map(function (adj) {
      const isUnexpected = unexpected.indexOf(adj.code) !== -1;
      return (
        '<div class="rt-receipt-line' +
        (isUnexpected ? ' is-unexpected' : '') +
        '">' +
        '<div class="rt-receipt-line-desc">' +
        '<span>' +
        esc(findPromoTitle(adj.code, scenario)) +
        '</span>' +
        '<span class="rt-receipt-line-code">' +
        (isUnexpected ? 'Unexpected offer · ' : '') +
        esc(adj.code) +
        '</span>' +
        '</div>' +
        '<span class="rt-receipt-line-amt">' +
        esc(formatINR(-Math.abs(adj.amount))) +
        '</span>' +
        '</div>'
      );
    });

    const cartShort = engRec.cart_id
      ? engRec.cart_id.slice(0, 12) + '…' + engRec.cart_id.slice(-4)
      : '';

    const evidenceHtml = liveState.evidenceOpen
      ? '<div class="rt-evidence-body">' +
        '<div class="rt-evidence-kv">' +
        '<span>Replay verification</span>' +
        '<span>' +
        (finding.reproduced ? 'Replayed with the same result' : 'Single run') +
        '</span>' +
        '</div>' +
        '<div class="rt-evidence-kv">' +
        '<span>Engine</span>' +
        '<span>Confirmed on Medusa v' +
        esc(finding.engine_version || '?') +
        '</span>' +
        '</div>' +
        '<div class="rt-evidence-kv">' +
        '<span>Medusa run IDs</span>' +
        '<span>' +
        esc((finding.run_ids || []).map((id) => '#' + id).join(', ')) +
        '</span>' +
        '</div>' +
        '<div class="rt-evidence-kv">' +
        '<span>Cart ID</span>' +
        '<span>' +
        esc(engRec.cart_id || '') +
        '</span>' +
        '</div>' +
        '<div class="rt-evidence-kv">' +
        '<span>Margin calculation</span>' +
        '<span>' +
        esc(formatINR(engContrib.paid)) +
        ' − ' +
        esc(formatINR(engContrib.cost_of_goods)) +
        ' − ' +
        esc(formatINR(engContrib.cost_of_free_goods)) +
        ' = ' +
        esc(formatINR(engContrib.contribution)) +
        '</span>' +
        '</div>' +
        '<p class="rt-formula-note">Formula: ' +
        esc(engContrib.formula || 'paid - cost of goods - cost of free goods') +
        '. Confirmed loss (' +
        esc(formatINR(finding.confirmed_loss)) +
        ') and shortfall against intent (' +
        esc(formatINR(finding.shortfall_vs_intent)) +
        ') are reported separately and never added together.</p>' +
        '</div>'
      : '';

    return (
      '<section class="rt-stage" aria-labelledby="step3-title">' +
      '<div class="rt-stage-head">' +
      '<div>' +
      '<div class="rt-stage-meta">' +
      '<span>Step 3 of 5</span>' +
      '<span aria-hidden="true">·</span>' +
      '<span>Leaking basket: ' +
      esc(basketLabel(finding.basket, scenario)) +
      '</span>' +
      '<span aria-hidden="true">·</span>' +
      '<span>Confirmed on Medusa v' +
      esc(finding.engine_version || '?') +
      '</span>' +
      '</div>' +
      '<h1 id="step3-title" class="rt-stage-title">' +
      esc(explain.headline) +
      '</h1>' +
      '<p class="rt-stage-sub is-impact">' +
      esc(explain.impact) +
      '</p>' +
      '</div>' +
      '<div class="rt-stage-cta">' +
      '<button type="button" class="rt-btn rt-btn-primary" data-action="goto-step" data-step="4">' +
      '<span>Find a fix</span>' +
      ICONS.arrowRight +
      '</button>' +
      '</div>' +
      '</div>' +
      '<div class="rt-leak-stage">' +
      /* Side-by-side Thermal Till Receipts */
      '<div class="rt-receipt-tray" aria-label="Side-by-side till receipt comparison">' +
      '<div class="rt-receipt-slot">' +
      '<article class="rt-receipt" aria-label="What you meant receipt">' +
      '<div class="rt-receipt-top">' +
      '<span class="rt-receipt-label">What you meant</span>' +
      '<span class="rt-receipt-sub">Intended rules · ' +
      esc(qty) +
      '× ' +
      esc(product.title) +
      '</span>' +
      '</div>' +
      '<div class="rt-receipt-lines">' +
      '<div class="rt-receipt-line">' +
      '<div class="rt-receipt-line-desc">' +
      '<span>' +
      esc(qty) +
      ' × ' +
      esc(product.title) +
      '</span>' +
      '<span class="rt-receipt-line-code">' +
      esc(formatINR(product.price)) +
      ' each</span>' +
      '</div>' +
      '<span class="rt-receipt-line-amt">' +
      esc(formatINR(intRec.subtotal)) +
      '</span>' +
      '</div>' +
      intDiscounts.join('') +
      (unexpected.length
        ? '<div class="rt-receipt-line is-spacer">' +
          '<span>Not meant to apply: ' +
          esc(unexpected.map(function (c) { return '“' + findPromoTitle(c, scenario) + '”'; }).join(', ')) +
          '</span>' +
          '</div>'
        : '') +
      '</div>' +
      '<div class="rt-receipt-total-row">' +
      '<span class="rt-receipt-total-label">What you meant</span>' +
      '<span class="rt-receipt-total-amt">' +
      esc(formatINR(intRec.total)) +
      '</span>' +
      '</div>' +
      '<div class="rt-receipt-margin">' +
      '<span>Margin after ' +
      esc(formatINR(goodsCost)) +
      ' goods cost</span>' +
      '<span class="rt-receipt-margin-val is-pos">' +
      esc(formatINR(intContrib.contribution, { plus: true })) +
      '</span>' +
      '</div>' +
      '</article>' +
      '</div>' +
      '<div class="rt-receipt-slot">' +
      '<article class="rt-receipt is-medusa" aria-label="What Medusa charged receipt">' +
      '<span class="rt-receipt-tag">' +
      esc(formatINR(-Math.abs(finding.confirmed_loss))) +
      ' loss</span>' +
      '<div class="rt-receipt-top">' +
      '<span class="rt-receipt-label">What Medusa charged</span>' +
      '<span class="rt-receipt-sub">Medusa v' +
      esc(finding.engine_version || '?') +
      (cartShort ? ' · ' + esc(cartShort) : '') +
      '</span>' +
      '</div>' +
      '<div class="rt-receipt-lines">' +
      '<div class="rt-receipt-line">' +
      '<div class="rt-receipt-line-desc">' +
      '<span>' +
      esc(qty) +
      ' × ' +
      esc(product.title) +
      '</span>' +
      '<span class="rt-receipt-line-code">' +
      esc(formatINR(product.price)) +
      ' each</span>' +
      '</div>' +
      '<span class="rt-receipt-line-amt">' +
      esc(formatINR(engRec.subtotal)) +
      '</span>' +
      '</div>' +
      engAdjustments.join('') +
      '</div>' +
      '<div class="rt-receipt-total-row">' +
      '<span class="rt-receipt-total-label">What Medusa charged</span>' +
      '<span class="rt-receipt-total-amt">' +
      esc(formatINR(engRec.total)) +
      '</span>' +
      '</div>' +
      '<div class="rt-receipt-margin">' +
      '<span>Margin after ' +
      esc(formatINR(goodsCost)) +
      ' goods cost</span>' +
      '<span class="rt-receipt-margin-val is-loss">' +
      esc(formatINR(engContrib.contribution)) +
      '</span>' +
      '</div>' +
      '</article>' +
      '</div>' +
      '</div>' +
      /* Plain-English Why + Collapsed Evidence */
      '<div class="rt-leak-explain-col">' +
      '<div class="rt-why-card">' +
      '<h2 class="rt-why-title">Why Medusa did this</h2>' +
      '<p class="rt-why-text">' +
      esc(explain.why) +
      '</p>' +
      '<div class="rt-figures-pair">' +
      '<div class="rt-figure-box">' +
      '<span class="rt-figure-label">Confirmed loss per order</span>' +
      '<span class="rt-figure-val is-loss">' +
      esc(formatINR(finding.confirmed_loss)) +
      '</span>' +
      '</div>' +
      '<div class="rt-figure-box">' +
      '<span class="rt-figure-label">Shortfall against intent</span>' +
      '<span class="rt-figure-val">' +
      esc(formatINR(finding.shortfall_vs_intent)) +
      '</span>' +
      '</div>' +
      '</div>' +
      '</div>' +
      '<div class="rt-evidence-panel">' +
      '<button type="button" class="rt-evidence-toggle" data-action="toggle-evidence" aria-expanded="' +
      (liveState.evidenceOpen ? 'true' : 'false') +
      '">' +
      '<span>' +
      (liveState.evidenceOpen ? 'Hide evidence' : 'Show evidence') +
      '</span>' +
      (liveState.evidenceOpen ? ICONS.chevronUp : ICONS.chevronDown) +
      '</button>' +
      evidenceHtml +
      '</div>' +
      '</div>' +
      '</div>' +
      '</section>'
    );
  }

  /* ---- Step 4: AI Suggests, Human Approves, Medusa Proves ---- */
  function renderStep4(story, liveState) {
    const scenario = story.scenario || {};
    const finding = story.scan && story.scan.findings && story.scan.findings[0];
    const fix = latestFix(story);
    const disabled = isMutatingDisabled(story);

    const isAiRunning = liveState.job && liveState.job.kind === 'ai' && liveState.job.status === 'running';
    const isApplyRunning = liveState.job && liveState.job.kind === 'apply' && liveState.job.status === 'running';

    // Sub-state 4D: Live Re-Test Checklist while Medusa proves the approved fix
    if (isApplyRunning) {
      return renderStep4Retest(story, liveState);
    }

    // Sub-state 4B: Lively AI Thinking State
    if (isAiRunning) {
      const elapsedSec = Math.max(0, Math.floor((Date.now() - liveState.job.startedAt) / 1000));
      const thinkSteps = [
        'Inspecting how Medusa applies order-total thresholds',
        'Comparing the leaking ' +
          (finding ? basketLabel(finding.basket, scenario) : '') +
          ' basket against your ' +
          ((scenario.known_good || []).length) +
          ' expected orders',
        'Drafting a candidate promotion change for your review',
      ];
      const activeIdx = Math.min(thinkSteps.length - 1, Math.floor(elapsedSec / 2.5));

      return (
        '<section class="rt-stage" aria-labelledby="step4-title">' +
        '<div class="rt-stage-head">' +
        '<div>' +
        '<div class="rt-stage-meta"><span>Step 4 of 5</span><span aria-hidden="true">·</span><span>Drafting candidate change</span></div>' +
        '<h1 id="step4-title" class="rt-stage-title">RedTag’s AI is drafting a fix…</h1>' +
        '<p class="rt-stage-sub">Nothing changes on Medusa while the AI thinks. You will review and approve any suggestion first.</p>' +
        '</div>' +
        '<div class="rt-stage-cta"><span class="mono" style="font-size:13px;color:var(--ink-secondary)">' +
        elapsedSec +
        ' s elapsed</span></div>' +
        '</div>' +
        '<div class="rt-thinking-card">' +
        '<div class="rt-thinking-bar-track" aria-hidden="true"><div class="rt-thinking-bar-fill"></div></div>' +
        '<div class="rt-thinking-steps">' +
        thinkSteps
          .map(function (label, idx) {
            const cls =
              idx < activeIdx
                ? 'rt-thinking-step is-done'
                : idx === activeIdx
                  ? 'rt-thinking-step is-active'
                  : 'rt-thinking-step';
            return (
              '<div class="' +
              cls +
              '">' +
              '<span>' +
              (idx < activeIdx ? ICONS.check : idx === activeIdx ? ICONS.arrowRight : '·') +
              '</span>' +
              '<span>' +
              esc(label) +
              '</span>' +
              '</div>'
            );
          })
          .join('') +
        '</div>' +
        '</div>' +
        '</section>'
      );
    }

    // Sub-state 4C: Pending candidate fix awaiting human approval
    const hasPendingFix = fix && !fix.regression && (fix.status === 'drafted' || fix.status === 'approved');
    if (hasPendingFix) {
      const change = fix.changeset && fix.changeset.changes && fix.changeset.changes[0];
      const plainChange = describeChange(change, scenario);
      const pred = fix.prediction || {};
      const servedModels = (fix.llm && fix.llm.served_models) || [];
      const isLlm = fix.source === 'llm';

      const predRows = (pred.baskets || [])
        .map(function (pb) {
          const name = pb.kind === 'finding' ? 'Leaking basket (' + basketLabel(pb.items, scenario) + ')' : pb.name;
          return (
            '<div class="rt-pred-row">' +
            '<span>' +
            esc(name) +
            '</span>' +
            '<span class="mono" style="font-weight:600;color:' +
            (pb.pass ? 'var(--proof-pass)' : 'var(--redtag)') +
            '">' +
            (pb.pass ? 'Expected pass' : 'Expected fail') +
            '</span>' +
            '</div>'
          );
        })
        .join('');

      return (
        '<section class="rt-stage" aria-labelledby="step4-title">' +
        '<div class="rt-stage-head">' +
        '<div>' +
        '<div class="rt-stage-meta">' +
        '<span>Step 4 of 5</span>' +
        '<span aria-hidden="true">·</span>' +
        '<span>' +
        (isLlm ? 'AI suggestion' : 'Ready-made candidate change') +
        '</span>' +
        '<span aria-hidden="true">·</span>' +
        '<span>Awaiting human approval</span>' +
        '</div>' +
        '<h1 id="step4-title" class="rt-stage-title">AI suggests, Medusa proves</h1>' +
        '<p class="rt-stage-sub">Review the candidate change below. Once approved, Medusa applies it and re-tests every basket.</p>' +
        '</div>' +
        '</div>' +
        '<div class="rt-approval-grid">' +
        '<article class="rt-suggestion-card">' +
        '<div class="rt-stage-meta" style="margin:0">' +
        '<span>Candidate change</span>' +
        (servedModels.length > 0
          ? '<span aria-hidden="true">·</span><span class="rt-model-credit">Suggested by ' +
            esc(servedModels.join(', ')) +
            '</span>'
          : '') +
        '</div>' +
        '<h2 class="rt-change-headline">' +
        esc(plainChange) +
        '</h2>' +
        '<p class="rt-change-why">' +
        esc(fix.changeset && fix.changeset.explanation) +
        '</p>' +
        '<div class="rt-prediction-tray">' +
        '<div class="rt-prediction-head">' +
        '<span class="rt-prediction-title">Model prediction</span>' +
        '<span class="rt-prediction-caveat">' +
        esc(pred.label || 'not engine evidence') +
        '</span>' +
        '</div>' +
        '<div class="rt-prediction-summary">' +
        '<span>Leaking basket blocked: <strong>' +
        (pred.finding_blocked ? 'Yes' : 'No') +
        '</strong></span>' +
        '<span>Expected customer orders preserved: <strong>' +
        (pred.known_good_preserved ? 'Yes' : 'No') +
        '</strong></span>' +
        '</div>' +
        (predRows ? '<div class="rt-pred-list">' + predRows + '</div>' : '') +
        '</div>' +
        '</article>' +
        '<aside class="rt-gate-card">' +
        '<h2 class="rt-gate-title">Approve to prove on Medusa</h2>' +
        '<p class="rt-gate-note">Nothing changes on the store until a person approves. If the re-test fails or breaks an expected discount, Medusa rolls back automatically.</p>' +
        '<div class="rt-field">' +
        '<label for="rt-approver-name">Your name (required)</label>' +
        '<input id="rt-approver-name" class="rt-input' +
        (liveState.approverError ? ' is-invalid' : '') +
        '" type="text" placeholder="e.g. Store manager" value="' +
        esc(liveState.approverName) +
        '" autocomplete="name"' +
        (disabled ? ' disabled' : '') +
        ' />' +
        (liveState.approverError
          ? '<span class="rt-field-error" role="alert">' + esc(liveState.approverError) + '</span>'
          : '') +
        '</div>' +
        '<div class="rt-gate-actions">' +
        '<button type="button" class="rt-btn rt-btn-primary" data-action="approve-fix" data-fix-id="' +
        esc(fix.id) +
        '"' +
        (disabled ? ' disabled' : '') +
        '>' +
        '<span>Approve &amp; prove it on Medusa</span>' +
        ICONS.arrowRight +
        '</button>' +
        '<button type="button" class="rt-btn rt-btn-ghost" data-action="reject-fix" data-fix-id="' +
        esc(fix.id) +
        '"' +
        (disabled ? ' disabled' : '') +
        '>' +
        'Reject suggestion' +
        '</button>' +
        '</div>' +
        '</aside>' +
        '</div>' +
        '</section>'
      );
    }

    // Sub-state 4A: Choose AI fix or ready-made secondary changes
    const readyButtons = READY_MADE_CHANGES.map(function (rc) {
      return (
        '<button type="button" class="rt-manual-btn" data-action="manual-fix" data-key="' +
        esc(rc.key) +
        '"' +
        (disabled ? ' disabled' : '') +
        '>' +
        '<span class="rt-manual-btn-title">' +
        esc(rc.label) +
        '</span>' +
        '<span class="rt-manual-btn-sub">' +
        esc(rc.subtitle) +
        '</span>' +
        '</button>'
      );
    }).join('');

    return (
      '<section class="rt-stage" aria-labelledby="step4-title">' +
      '<div class="rt-stage-head">' +
      '<div>' +
      '<div class="rt-stage-meta"><span>Step 4 of 5</span><span aria-hidden="true">·</span><span>Candidate change</span></div>' +
      '<h1 id="step4-title" class="rt-stage-title">AI suggests, Medusa proves</h1>' +
      '<p class="rt-stage-sub">The AI drafts a configuration change for ' +
      esc(finding ? basketLabel(finding.basket, scenario) : 'the leaking basket') +
      '. Medusa’s live re-test is the proof—not the AI.</p>' +
      '</div>' +
      '</div>' +
      '<div class="rt-fix-choice-grid">' +
      '<article class="rt-ai-launch-card">' +
      '<div>' +
      '<span class="rt-kicker">Recommended next step</span>' +
      '<h2 class="rt-ai-launch-title">Let RedTag’s AI suggest a fix</h2>' +
      '<p class="rt-ai-launch-desc">RedTag reads Medusa’s rule evaluation order and drafts a targeted promotion change that stops the ₹50 loss while aiming to keep genuine customer discounts intact. Nothing changes until you approve.</p>' +
      '</div>' +
      '<div>' +
      '<button type="button" class="rt-btn rt-btn-primary" data-action="ask-ai"' +
      (disabled ? ' disabled' : '') +
      '>' +
      '<span>Ask RedTag’s AI for a fix</span>' +
      ICONS.arrowRight +
      '</button>' +
      '</div>' +
      '</article>' +
      '<aside class="rt-manual-card">' +
      '<span class="rt-kicker">Or test a ready-made change</span>' +
      '<div class="rt-manual-list">' +
      readyButtons +
      '</div>' +
      '</aside>' +
      '</div>' +
      '</section>'
    );
  }

  function renderStep4Retest(story, liveState) {
    const scenario = story.scenario || {};
    const rtFinding = story.scan && story.scan.findings && story.scan.findings[0];
    const leakLabel = rtFinding ? basketLabel(rtFinding.basket, scenario) : 'leaking basket';
    const nKnownGood = (scenario.known_good || []).length;
    const nBaskets = (story.scan && story.scan.baskets && story.scan.baskets.length) || '';
    const events = (liveState.job && liveState.job.events) || [];
    const byStage = {};
    events.forEach(function (ev) {
      byStage[ev.stage] = ev.info || {};
    });

    const applyDone = Boolean(byStage.apply);
    const failingInfo = byStage.regress_failing;
    const knownGoodInfo = byStage.regress_known_good;
    const boundsInfo = byStage.regress_bounds;
    const allDone = Boolean(byStage.done);

    const failRes = failingInfo && failingInfo.results && failingInfo.results[0];
    const kgList = (knownGoodInfo && knownGoodInfo.results) || [];
    const kgPassed = kgList.length > 0 && kgList.every((k) => k.passed);
    const boundsPass =
      boundsInfo &&
      (boundsInfo.below_floor || []).length === 0 &&
      (boundsInfo.gives_less_than_intended || []).length === 0;

    const rows = [
      {
        title: 'Apply candidate change on Medusa v' + ((story.engine && story.engine.version) || '?'),
        sub: applyDone ? 'Promotion rule updated on live Medusa engine.' : 'Updating promotion rule…',
        state: applyDone ? 'pass' : 'running',
        right: applyDone ? 'Applied' : 'Running…',
      },
      {
        title: 'Re-test leaking basket (' + leakLabel + ')',
        sub: failRes
          ? 'Before ' +
            formatINR(failRes.before_total) +
            ' → After ' +
            formatINR(failRes.after_total) +
            ' (margin ' +
            formatINR(failRes.after_contribution, { plus: true }) +
            ')'
          : applyDone
            ? 'Ringing up the ' + leakLabel + ' cart…'
            : 'Waiting…',
        state: failRes ? (failRes.pass ? 'pass' : 'fail') : applyDone ? 'running' : 'pending',
        right: failRes ? (failRes.pass ? 'Cleared' : 'Still leaking') : applyDone ? 'Checking…' : 'Queued',
      },
      {
        title: 'Verify expected customer orders',
        sub:
          kgList.length > 0
            ? kgList
                .map((k) => k.name + ': ' + (k.passed ? 'pass' : 'fail'))
                .join(' · ')
            : failRes
              ? 'Checking ' + nKnownGood + ' baseline orders…'
              : 'Waiting…',
        state: kgList.length > 0 ? (kgPassed ? 'pass' : 'fail') : failRes ? 'running' : 'pending',
        right:
          kgList.length > 0
            ? kgList.filter((k) => k.passed).length + ' / ' + kgList.length + ' passed'
            : failRes
              ? 'Checking…'
              : 'Queued',
      },
      {
        title: 'Re-scan all bounded baskets',
        sub: boundsInfo
          ? boundsInfo.cleared +
            ' of ' +
            boundsInfo.baskets +
            ' baskets cleared within tested limits' +
            ((boundsInfo.gives_less_than_intended || []).length > 0
              ? ' (' + boundsInfo.gives_less_than_intended.length + ' lost intended discount)'
              : '')
          : kgList.length > 0
            ? 'Ringing up all ' + nBaskets + ' baskets on Medusa…'
            : 'Waiting…',
        state: boundsInfo ? (boundsPass ? 'pass' : 'fail') : kgList.length > 0 ? 'running' : 'pending',
        right: boundsInfo ? boundsInfo.cleared + ' / ' + boundsInfo.baskets + ' cleared' : kgList.length > 0 ? 'Checking…' : 'Queued',
      },
    ];

    const listHtml = rows
      .map(function (r) {
        const cls =
          r.state === 'pass'
            ? 'rt-check-item is-pass'
            : r.state === 'fail'
              ? 'rt-check-item is-fail'
              : r.state === 'running'
                ? 'rt-check-item is-running'
                : 'rt-check-item';
        const icon =
          r.state === 'pass'
            ? ICONS.check
            : r.state === 'fail'
              ? ICONS.cross
              : r.state === 'running'
                ? ICONS.arrowRight
                : '·';
        return (
          '<li class="' +
          cls +
          '">' +
          '<div class="rt-check-left">' +
          '<span class="rt-check-icon" aria-hidden="true">' +
          icon +
          '</span>' +
          '<div>' +
          '<div class="rt-check-title">' +
          esc(r.title) +
          '</div>' +
          '<div class="rt-check-sub">' +
          esc(r.sub) +
          '</div>' +
          '</div>' +
          '</div>' +
          '<span class="rt-check-right">' +
          esc(r.right) +
          '</span>' +
          '</li>'
        );
      })
      .join('');

    const activeFix = latestFix(story);
    const activeChange =
      activeFix && activeFix.changeset && activeFix.changeset.changes && activeFix.changeset.changes[0];

    return (
      '<section class="rt-stage" aria-labelledby="step4-retest-title">' +
      '<div class="rt-stage-head">' +
      '<div>' +
      '<div class="rt-stage-meta"><span>Step 4 of 5</span><span aria-hidden="true">·</span><span>Live Medusa proof</span></div>' +
      '<h1 id="step4-retest-title" class="rt-stage-title">Proving the change on Medusa…</h1>' +
      '<p class="rt-stage-sub">' +
      esc(activeChange ? describeChange(activeChange, scenario) : 'Applying change and re-testing every basket.') +
      '</p>' +
      '</div>' +
      '</div>' +
      '<div class="rt-retest-card">' +
      '<ul class="rt-checklist">' +
      listHtml +
      '</ul>' +
      (allDone ? '<p class="rt-stage-sub" style="margin:0">Preparing verdict…</p>' : '') +
      '</div>' +
      '</section>'
    );
  }

  /* ---- Step 5: Verdict (5a Fixed / 5b Intent Regression / 5c Not Fixed / No Leaks) ---- */
  function renderStep5(story) {
    const scenario = story.scenario || {};
    const scan = story.scan;
    const version = (scan && scan.engine_version) || (story.engine && story.engine.version) || '?';
    const findings = (scan && scan.findings) || [];
    const fix = latestFix(story);
    const disabled = isMutatingDisabled(story);

    // Determine verdict tone, headline & sub-line strictly per Brief §3 & §5
    let toneClass = 'is-fixed';
    let iconHtml = ICONS.check;
    let headline = 'No leaks found within the tested limits.';
    let subline =
      'Confirmed on Medusa v' +
      version +
      ' across all ' +
      ((scan && scan.baskets && scan.baskets.length) || 6) +
      ' tested baskets and ' +
      ((scenario.known_good && scenario.known_good.length) || 3) +
      ' expected customer orders.';
    let canRetryFix = false;

    if (findings.length > 0 && fix && fix.regression) {
      const approver = fix.approval && fix.approval.by ? 'Approved by ' + fix.approval.by + '. ' : '';
      if (fix.status === 'fixed') {
        toneClass = 'is-fixed';
        iconHtml = ICONS.check;
        headline = 'No leaks left within the tested limits.';
        subline =
          approver +
          'Confirmed on Medusa v' +
          version +
          ' — every tested basket cleared and expected customer discounts remain intact.';
      } else if (fix.status === 'exploit_blocked_intent_regression_failed') {
        toneClass = 'is-regression';
        iconHtml = ICONS.warn;
        headline = 'Exploit blocked; business intent regression failed.';
        subline =
          'The change stops the leak but takes away a discount the shop meant to give; Medusa was put back the way it was.';
        canRetryFix = true;
      } else {
        toneClass = 'is-not-fixed';
        iconHtml = ICONS.cross;
        headline = 'That change did not stop the leak.';
        subline =
          'Medusa still sells the ' +
          basketLabel(findings[0].basket, scenario) +
          ' basket at a loss; the change was rolled back.';
        canRetryFix = true;
      }
    }

    // Build "Checked" list strictly from fixture fields
    const checkedRows = [];

    if (fix && fix.changeset && fix.changeset.changes && fix.changeset.changes[0]) {
      checkedRows.push({
        label: 'Candidate change tested',
        val: describeChange(fix.changeset.changes[0], scenario),
        tone: 'neutral',
      });
    }

    if (fix && fix.regression) {
      const reg = fix.regression;
      const failItem = reg.failing && reg.failing[0];
      if (failItem) {
        checkedRows.push({
          label: 'Leaking order (' + basketLabel(failItem.items, scenario) + ')',
          val:
            formatINR(failItem.before_total) +
            ' → ' +
            formatINR(failItem.after_total) +
            ' (' +
            (failItem.pass ? 'Cleared' : 'Still loses money') +
            ')',
          tone: failItem.pass ? 'pass' : 'fail',
        });
      }

      (reg.known_good || []).forEach(function (kg) {
        checkedRows.push({
          label: 'Expected order: ' + kg.name,
          val: kg.passed ? 'Passed' : 'Failed',
          tone: kg.passed ? 'pass' : 'fail',
        });
      });

      if (reg.bounds) {
        const b = reg.bounds;
        const boundsOk =
          (b.below_floor || []).length === 0 && (b.gives_less_than_intended || []).length === 0;
        checkedRows.push({
          label: 'Bounded basket sweep (up to ' + ((b.bounds && b.bounds.max_units_per_sku) || 6) + ' units)',
          val: b.cleared + ' of ' + b.baskets + ' cleared',
          tone: boundsOk ? 'pass' : 'fail',
        });
      }

      if (reg.z3) {
        const z = reg.z3;
        const zb = (z.below_floor && z.below_floor.status) || '?';
        const maxU = (z.below_floor && z.below_floor.bounds && z.below_floor.bounds.max_units_per_sku) || '?';
        let val, tone;
        if (!z.modelled) {
          val = 'Outside what the solver models; basket sweep only';
          tone = 'neutral';
        } else if (zb === 'unsat' && z.agrees !== false) {
          val = 'None lose money (exhaustive in model)';
          tone = 'pass';
        } else if (zb === 'sat') {
          val = 'Loss in model: ' + basketLabel((z.below_floor.witness || {}).basket || {}, scenario);
          tone = 'fail';
        } else {
          val = 'No claim made';
          tone = 'neutral';
        }
        checkedRows.push({ label: 'Z3 solver: every basket up to ' + maxU + ' units', val: val, tone: tone });
      }

      if (fix.rolled_back) {
        checkedRows.push({
          label: 'Store configuration state',
          val: 'Rolled back on Medusa v' + version,
          tone: 'fail',
        });
      }
    } else if (scan) {
      (scan.known_good_baseline || []).forEach(function (kg) {
        checkedRows.push({
          label: 'Expected order: ' + kg.name,
          val: kg.passed ? 'Passed' : 'Differed',
          tone: kg.passed ? 'pass' : 'fail',
        });
      });
      checkedRows.push({
        label: 'Bounded basket sweep',
        val:
          ((scan.counts && scan.counts.cleared) || 0) +
          ' of ' +
          ((scan.baskets && scan.baskets.length) || 0) +
          ' cleared',
        tone: findings.length === 0 ? 'pass' : 'fail',
      });
    }

    const checkedHtml = checkedRows
      .map(function (row) {
        const valCls =
          row.tone === 'pass'
            ? 'rt-checked-val is-pass'
            : row.tone === 'fail'
              ? 'rt-checked-val is-fail'
              : 'rt-checked-val';
        const icon =
          row.tone === 'pass'
            ? '<span style="color:var(--proof-pass)">' + ICONS.check + '</span>'
            : row.tone === 'fail'
              ? '<span style="color:var(--redtag)">' + ICONS.cross + '</span>'
              : '<span style="color:var(--ink-muted)">·</span>';
        return (
          '<li class="rt-checked-row">' +
          '<span class="rt-checked-label">' +
          icon +
          '<span>' +
          esc(row.label) +
          '</span>' +
          '</span>' +
          '<span class="' +
          valCls +
          '">' +
          esc(row.val) +
          '</span>' +
          '</li>'
        );
      })
      .join('');

    const warningsHtml =
      fix && Array.isArray(fix.warnings) && fix.warnings.length > 0
        ? fix.warnings
            .map(function (w) {
              return '<div class="rt-warning-note">' + esc(w) + '</div>';
            })
            .join('')
        : '';

    const notCheckedHtml = (scenario.not_checked || [])
      .map(function (item) {
        return (
          '<li class="rt-uncovered-item">' +
          '<span class="rt-uncovered-dash" aria-hidden="true">—</span>' +
          '<span>' +
          esc(item) +
          '</span>' +
          '</li>'
        );
      })
      .join('');

    const scanId = scan && scan.id;
    const findingId = findings[0] && findings[0].id;
    const fixId = fix && fix.id;
    const firstRunId = findings[0] && findings[0].run_ids && findings[0].run_ids[0];
    const reportHref = scanId ? '/api/scans/' + encodeURIComponent(scanId) + '/report.html' : '#/';

    return (
      '<section class="rt-stage" aria-labelledby="step5-title">' +
      '<div class="rt-verdict-banner ' +
      toneClass +
      '">' +
      '<div class="rt-verdict-lead">' +
      '<div class="rt-verdict-mark" aria-hidden="true">' +
      iconHtml +
      '</div>' +
      '<div>' +
      '<div class="rt-stage-meta" style="margin-bottom:4px">' +
      '<span>Step 5 of 5</span>' +
      '<span aria-hidden="true">·</span>' +
      '<span>Confirmed on Medusa v' +
      esc(version) +
      '</span>' +
      '</div>' +
      '<h1 id="step5-title" class="rt-verdict-title">' +
      esc(headline) +
      '</h1>' +
      '<p class="rt-verdict-sub">' +
      esc(subline) +
      '</p>' +
      '</div>' +
      '</div>' +
      (canRetryFix
        ? '<div class="rt-stage-cta">' +
          '<button type="button" class="rt-btn rt-btn-primary" data-action="try-another-fix"' +
          (disabled ? ' disabled' : '') +
          '>' +
          '<span>Try another fix</span>' +
          ICONS.arrowRight +
          '</button>' +
          '</div>'
        : '') +
      '</div>' +
      '<div class="rt-verdict-columns">' +
      '<article class="rt-scope-card">' +
      '<h2 class="rt-scope-heading">Checked on Medusa v' +
      esc(version) +
      '</h2>' +
      '<ul class="rt-checked-list">' +
      checkedHtml +
      '</ul>' +
      warningsHtml +
      '</article>' +
      '<aside class="rt-scope-card is-uncovered">' +
      '<h2 class="rt-scope-heading">Not covered in this scan</h2>' +
      '<ul class="rt-uncovered-list">' +
      notCheckedHtml +
      '</ul>' +
      '<div class="rt-bounds-line" style="margin-top:auto">' +
      '<span>Tested up to ' +
      esc((scenario.bounds && scenario.bounds.max_units_per_sku) || 6) +
      ' units per SKU</span>' +
      (scenario.synthetic ? '<span aria-hidden="true">·</span><span>Synthetic demo data</span>' : '') +
      '</div>' +
      '</aside>' +
      '</div>' +
      '<div class="rt-verdict-actions">' +
      '<div class="rt-verdict-btn-group">' +
      '<a href="' +
      esc(reportHref) +
      '" target="_blank" rel="noopener" class="rt-btn rt-btn-ink" data-action="open-report">' +
      '<span>Open the full report</span>' +
      ICONS.external +
      '</a>' +
      '<button type="button" class="rt-btn rt-btn-secondary" data-action="start-over"' +
      (disabled ? ' disabled' : '') +
      '>Start over</button>' +
      '<a href="/expert" class="rt-btn rt-btn-ghost" data-action="open-expert" data-hash="#/expert">Expert view</a>' +
      '</div>' +
      '<div class="rt-expert-links" aria-label="Expert detail links">' +
      (scanId
        ? '<a href="/expert#/scan/' +
          esc(scanId) +
          '" data-action="open-expert" data-hash="#/scan/' +
          esc(scanId) +
          '">Scan</a>'
        : '') +
      (findingId
        ? '<span aria-hidden="true">·</span><a href="/expert#/finding/' +
          esc(findingId) +
          '" data-action="open-expert" data-hash="#/finding/' +
          esc(findingId) +
          '">Finding</a>'
        : '') +
      (fixId
        ? '<span aria-hidden="true">·</span><a href="/expert#/fix/' +
          esc(fixId) +
          '" data-action="open-expert" data-hash="#/fix/' +
          esc(fixId) +
          '">Fix</a>'
        : '') +
      (firstRunId
        ? '<span aria-hidden="true">·</span><a href="/expert#/run/' +
          esc(firstRunId) +
          '" data-action="open-expert" data-hash="#/run/' +
          esc(firstRunId) +
          '">Run #' +
          esc(firstRunId) +
          '</a>'
        : '') +
      '</div>' +
      '</div>' +
      '</section>'
    );
  }

  /* ---- Discrete Collapsible Demo Bar (Jump to any fixture state) ---- */
  function renderDemoDock(liveState) {
    if (!DEMO) return '';
    if (!liveState.demoDrawerOpen) {
      return (
        '<div class="rt-demo-dock">' +
        '<button type="button" class="rt-demo-trigger" data-action="toggle-demo">Demo states</button>' +
        '</div>'
      );
    }

    const presets = [
      { key: 'state_1_before_scan', label: '1. Before scan' },
      { key: 'state_3_leak_found', label: '3. Leak found' },
      { key: 'state_4_ai_fix_awaiting_approval', label: '4. AI suggestion' },
      { key: 'state_5a_verdict_fixed', label: '5a. Fixed' },
      { key: 'state_5b_verdict_intent_regression_failed', label: '5b. Regression failed' },
      { key: 'state_5c_verdict_not_fixed', label: '5c. Not fixed' },
      { key: 'state_no_leaks', label: 'No leaks' },
      { key: 'state_offline', label: 'Engine offline' },
      { key: 'state_ai_error', label: 'AI error' },
    ];

    const chips = presets
      .map(function (p) {
        return (
          '<button type="button" class="rt-demo-chip' +
          (liveState.activePreset === p.key ? ' is-active' : '') +
          '" data-action="load-preset" data-preset="' +
          esc(p.key) +
          '">' +
          esc(p.label) +
          '</button>'
        );
      })
      .join('');

    return (
      '<div class="rt-demo-dock" role="region" aria-label="Demo fixture switcher">' +
      '<div class="rt-demo-drawer">' +
      '<div class="rt-demo-drawer-head">' +
      '<span>Jump to any fixture state · Mode: <strong style="color:#fff">' +
      (MOCK ? 'Mock replay' : 'Live /api') +
      '</strong></span>' +
      '<div class="rt-demo-drawer-row">' +
      '<button type="button" class="rt-demo-chip" data-action="toggle-mock">' +
      (MOCK ? 'Switch to Live API' : 'Switch to Mock') +
      '</button>' +
      '<button type="button" class="rt-demo-chip" data-action="toggle-demo">Hide</button>' +
      '</div>' +
      '</div>' +
      '<div class="rt-demo-drawer-row">' +
      chips +
      '</div>' +
      '</div>' +
      '</div>'
    );
  }

  /* ---- Mock Modal for Full Report / Expert View ---- */
  function renderModal(story, liveState) {
    if (!liveState.modal) return '';
    const m = liveState.modal;
    let body = '';
    if (m.kind === 'report') {
      const scan = story.scan || {};
      const finding = (scan.findings && scan.findings[0]) || null;
      const fix = latestFix(story);
      body =
        '<p style="margin:0;color:var(--ink-secondary)">Mock preview of <span class="mono">/api/scans/' +
        esc(scan.id || '') +
        '/report.html</span>. When connected to the live backend, this opens the server-generated HTML report in a new tab.</p>' +
        '<div class="rt-ledger-rows">' +
        '<div class="rt-ledger-row"><span class="rt-ledger-label">Scan ID</span><span class="rt-ledger-val">' +
        esc(scan.id || '—') +
        '</span></div>' +
        '<div class="rt-ledger-row"><span class="rt-ledger-label">Medusa version</span><span class="rt-ledger-val">v' +
        esc(scan.engine_version || '?') +
        '</span></div>' +
        '<div class="rt-ledger-row"><span class="rt-ledger-label">Confirmed loss per order</span><span class="rt-ledger-val">' +
        esc(finding ? formatINR(finding.confirmed_loss) : '₹0') +
        '</span></div>' +
        '<div class="rt-ledger-row"><span class="rt-ledger-label">Shortfall against intent</span><span class="rt-ledger-val">' +
        esc(finding ? formatINR(finding.shortfall_vs_intent) : '₹0') +
        '</span></div>' +
        '<div class="rt-ledger-row"><span class="rt-ledger-label">Latest fix status</span><span class="rt-ledger-val">' +
        esc(fix ? fix.status : 'none') +
        '</span></div>' +
        '</div>';
    } else {
      body =
        '<p style="margin:0;color:var(--ink-secondary)">Mock preview of expert route <span class="mono">' +
        esc(m.hash || '#/expert') +
        '</span>. On the live server this navigates to the existing expert page.</p>' +
        '<pre class="rt-pre">' +
        esc(JSON.stringify(story, null, 2)) +
        '</pre>';
    }

    return (
      '<div class="rt-modal-backdrop" data-action="close-modal-backdrop">' +
      '<div class="rt-modal" role="dialog" aria-modal="true" aria-labelledby="rt-modal-title">' +
      '<div class="rt-modal-head">' +
      '<h2 id="rt-modal-title" class="rt-modal-title">' +
      esc(m.title) +
      '</h2>' +
      '<button type="button" class="rt-btn rt-btn-ghost rt-btn-sm" data-action="close-modal">Close</button>' +
      '</div>' +
      '<div class="rt-modal-body">' +
      body +
      '</div>' +
      '</div>' +
      '</div>'
    );
  }

  function isMutatingDisabled(story) {
    if (!story) return true;
    if (story.readonly) return true;
    if (story.engine && story.engine.online === false) return true;
    if (live.job && live.job.status === 'running') return true;
    return false;
  }

  /* ------------------------------------------------------------------------
     Single Deterministic Renderer: render(story, liveState)
     ------------------------------------------------------------------------ */
  let lastRenderedStep = null;

  function render(story, liveState) {
    const root = document.getElementById('app');
    if (!root || !story) return;

    const stepChanged = lastRenderedStep !== liveState.activeStep;
    lastRenderedStep = liveState.activeStep;

    let stageHtml = '';
    switch (liveState.activeStep) {
      case 1:
        stageHtml = renderStep1(story);
        break;
      case 2:
        stageHtml = renderStep2(story, liveState);
        break;
      case 3:
        stageHtml = renderStep3(story, liveState);
        break;
      case 4:
        stageHtml = renderStep4(story, liveState);
        break;
      case 5:
      default:
        stageHtml = renderStep5(story);
        break;
    }

    if (stepChanged) {
      stageHtml = stageHtml.replace('class="rt-stage"', 'class="rt-stage is-entering"');
    }

    root.innerHTML =
      renderTopBar(story, liveState) +
      renderNoticeBars(story, liveState) +
      '<main class="rt-stage-wrap">' +
      stageHtml +
      '</main>' +
      renderDemoDock(liveState) +
      renderModal(story, liveState);

    // Keep live feed scrolled to latest line during scan
    const feed = root.querySelector('.rt-feed-list');
    if (feed && liveState.job && liveState.job.kind === 'scan') {
      feed.scrollTop = feed.scrollHeight;
    }
  }

  /* ------------------------------------------------------------------------
     Job Polling Orchestrator (600 ms interval for live, 260 ms for mock smooth UX)
     ------------------------------------------------------------------------ */
  async function runPolledJob(kind, startFn, onDone) {
    clearTimers();
    live.job = {
      kind,
      id: null,
      status: 'running',
      events: [],
      error: null,
      startedAt: Date.now(),
      retryFn: function () {
        runPolledJob(kind, startFn, onDone);
      },
    };
    render(currentStory, live);

    if (kind === 'ai') {
      live.aiTickTimer = setInterval(function () {
        if (live.job && live.job.kind === 'ai' && live.job.status === 'running') {
          render(currentStory, live);
        }
      }, 900);
    }

    let started;
    try {
      started = await startFn();
    } catch (err) {
      clearTimers();
      live.job.status = 'error';
      live.job.error = err && err.message ? err.message : 'Unable to reach RedTag.';
      render(currentStory, live);
      return;
    }

    live.job.id = started.job_id;
    let cursor = 0;
    const pollDelay = MOCK ? 260 : 600;

    async function tick() {
      if (!live.job || live.job.id !== started.job_id) return;
      try {
        const res = await api.pollJob(started.job_id, cursor);
        const incoming = Array.isArray(res.events) ? res.events : [];
        if (incoming.length > 0) {
          incoming.forEach(function (ev) {
            live.job.events.push(ev);
            if (kind === 'scan' && ev.stage === 'basket') {
              if (ev.info && ev.info.status === 'finding_candidate') {
                sfx.leakAlert();
              } else {
                sfx.scanBeep();
              }
            } else if (kind === 'apply' && ev.stage !== 'done') {
              sfx.tick();
            }
          });
          cursor = live.job.events.length;
        }

        if (res.status === 'running') {
          if (incoming.length > 0) {
            render(currentStory, live);
          }
          live.pollTimer = setTimeout(tick, pollDelay);
          return;
        }

        clearTimers();
        if (res.status === 'error' || res.error) {
          live.job.status = 'error';
          live.job.error = res.error || 'The job stopped before finishing.';
          render(currentStory, live);
          return;
        }

        live.job.status = 'done';
        currentStory = await api.story();
        live.job = null;
        if (typeof onDone === 'function') onDone(currentStory);
        render(currentStory, live);
      } catch (err) {
        clearTimers();
        if (live.job) {
          live.job.status = 'error';
          live.job.error = err && err.message ? err.message : 'Lost connection while polling.';
        }
        render(currentStory, live);
      }
    }

    live.pollTimer = setTimeout(tick, pollDelay);
  }

  /* ------------------------------------------------------------------------
     User Actions & Event Delegation
     ------------------------------------------------------------------------ */
  async function handleStartScan() {
    if (isMutatingDisabled(currentStory)) return;
    live.activeStep = 2;
    live.activePreset = '';
    await runPolledJob(
      'scan',
      function () {
        return api.startScan();
      },
      function (story) {
        const findings = (story.scan && story.scan.findings) || [];
        if (findings.length === 0) {
          live.activeStep = 5;
          sfx.verdictPass();
        } else {
          // Stay on Step 2 briefly showing the final red-tagged tally; user clicks "Inspect the leak"
          live.activeStep = 2;
        }
      }
    );
  }

  async function handleAskAI() {
    if (isMutatingDisabled(currentStory)) return;
    const finding = currentStory && currentStory.scan && currentStory.scan.findings[0];
    if (!finding) return;
    live.activeStep = 4;
    live.approverError = '';
    live.activePreset = '';
    await runPolledJob(
      'ai',
      function () {
        return api.draftFix(finding.id, { mode: 'llm' });
      },
      function () {
        live.activeStep = 4;
        sfx.tick();
      }
    );
  }

  async function handleManualFix(key) {
    if (isMutatingDisabled(currentStory)) return;
    const finding = currentStory && currentStory.scan && currentStory.scan.findings[0];
    const preset = READY_MADE_CHANGES.find((r) => r.key === key);
    if (!finding || !preset) return;
    live.approverError = '';
    live.activePreset = '';
    try {
      await api.draftFix(finding.id, { mode: 'manual', changeset: preset.changeset });
      currentStory = await api.story();
      live.activeStep = 4;
      sfx.tick();
      render(currentStory, live);
    } catch (err) {
      live.job = {
        kind: 'manual',
        status: 'error',
        error: err && err.message ? err.message : 'Could not prepare change.',
        retryFn: function () {
          handleManualFix(key);
        },
      };
      render(currentStory, live);
    }
  }

  async function handleApproveOrReject(fixId, decision) {
    if (isMutatingDisabled(currentStory)) return;
    const nameInput = document.getElementById('rt-approver-name');
    const name = ((nameInput && nameInput.value) || live.approverName || '').trim();
    live.approverName = name;

    if (!name) {
      live.approverError = 'Please enter your name before recording a decision.';
      render(currentStory, live);
      const refreshed = document.getElementById('rt-approver-name');
      if (refreshed) refreshed.focus();
      return;
    }

    live.approverError = '';
    const current = latestFix(currentStory);
    const alreadyApproved = decision === 'approve' && current && current.id === fixId && current.status === 'approved';
    try {
      if (!alreadyApproved) await api.decide(fixId, decision, name);
      if (decision === 'reject') {
        currentStory = await api.story();
        live.activeStep = 4;
        render(currentStory, live);
        return;
      }

      // Approved → apply & prove on Medusa
      await runPolledJob(
        'apply',
        function () {
          return api.apply(fixId);
        },
        function (story) {
          live.activeStep = 5;
          const f = latestFix(story);
          if (f && f.status === 'fixed') {
            sfx.verdictPass();
          } else {
            sfx.verdictWarn();
          }
        }
      );
    } catch (err) {
      live.job = {
        kind: 'decide',
        status: 'error',
        error: err && err.message ? err.message : 'Could not save approval decision.',
        retryFn: function () {
          handleApproveOrReject(fixId, decision);
        },
      };
      render(currentStory, live);
    }
  }

  async function handleStartOver() {
    if (isMutatingDisabled(currentStory)) return;
    live.evidenceOpen = false;
    live.approverError = '';
    live.activePreset = 'state_1_before_scan';
    await runPolledJob(
      'reset',
      function () {
        return api.reset();
      },
      function () {
        live.activeStep = 1;
      }
    );
  }

  function loadPreset(presetKey) {
    clearTimers();
    MOCK = true;
    live.activePreset = presetKey;
    live.evidenceOpen = false;
    live.approverError = '';
    live.modal = null;

    if (presetKey === 'state_ai_error') {
      mockStore.currentStory = deepClone(FIXTURES.state_3_leak_found);
      currentStory = deepClone(FIXTURES.state_3_leak_found);
      live.activeStep = 4;
      live.job = {
        kind: 'ai',
        status: 'error',
        error:
          'The free AI model did not respond in time (rate limited). You can try again or choose a ready-made change below.',
        retryFn: function () {
          handleAskAI();
        },
      };
      render(currentStory, live);
      return;
    }

    const fixture = FIXTURES[presetKey] || FIXTURES.state_1_before_scan;
    mockStore.currentStory = deepClone(fixture);
    currentStory = deepClone(fixture);
    live.job = null;
    live.activeStep = deriveStoryStep(currentStory);
    render(currentStory, live);
  }

  function attachEvents() {
    const root = document.getElementById('app');
    if (!root) return;

    root.addEventListener('click', function (e) {
      const target = e.target.closest('[data-action]');
      if (!target) return;
      const action = target.getAttribute('data-action');

      switch (action) {
        case 'brand-home':
          e.preventDefault();
          if (!live.job || live.job.status !== 'running') {
            live.activeStep = 1;
            render(currentStory, live);
          }
          break;
        case 'goto-step': {
          const stepNum = Number(target.getAttribute('data-step'));
          if (stepNum >= 1 && stepNum <= 5 && stepNum <= maxUnlockedStep(currentStory)) {
            live.activeStep = stepNum;
            render(currentStory, live);
          }
          break;
        }
        case 'toggle-sound':
          live.soundEnabled = !live.soundEnabled;
          if (live.soundEnabled) sfx.tick();
          render(currentStory, live);
          break;
        case 'start-scan':
          handleStartScan();
          break;
        case 'toggle-evidence':
          live.evidenceOpen = !live.evidenceOpen;
          render(currentStory, live);
          break;
        case 'ask-ai':
          handleAskAI();
          break;
        case 'manual-fix':
          handleManualFix(target.getAttribute('data-key'));
          break;
        case 'approve-fix':
          handleApproveOrReject(target.getAttribute('data-fix-id'), 'approve');
          break;
        case 'reject-fix':
          handleApproveOrReject(target.getAttribute('data-fix-id'), 'reject');
          break;
        case 'try-another-fix':
          if (currentStory && currentStory.scan && Array.isArray(currentStory.scan.fixes)) {
            // Keep history intact; push a rejected sentinel? No — just jump to Step 4A cleanly
            // by showing the choice view when the latest fix already has a regression.
            live.activeStep = 4;
            live.job = null;
            render(currentStory, live);
          }
          break;
        case 'start-over':
          handleStartOver();
          break;
        case 'retry-job':
          if (live.job && typeof live.job.retryFn === 'function') {
            const fn = live.job.retryFn;
            live.job = null;
            fn();
          } else {
            live.job = null;
            render(currentStory, live);
          }
          break;
        case 'toggle-demo':
          live.demoDrawerOpen = !live.demoDrawerOpen;
          render(currentStory, live);
          break;
        case 'load-preset':
          loadPreset(target.getAttribute('data-preset'));
          break;
        case 'toggle-mock':
          MOCK = !MOCK;
          live.job = null;
          init();
          break;
        case 'open-report':
          if (MOCK) {
            e.preventDefault();
            live.modal = { title: 'Full scan report', kind: 'report' };
            render(currentStory, live);
          }
          break;
        case 'open-expert':
          if (MOCK) {
            e.preventDefault();
            live.modal = {
              title: 'Expert view',
              kind: 'expert',
              hash: target.getAttribute('data-hash') || '#/expert',
            };
            render(currentStory, live);
          }
          break;
        case 'close-modal':
          live.modal = null;
          render(currentStory, live);
          break;
        case 'close-modal-backdrop':
          if (e.target === target) {
            live.modal = null;
            render(currentStory, live);
          }
          break;
        default:
          break;
      }
    });

    root.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && live.modal) {
        live.modal = null;
        render(currentStory, live);
        return;
      }
      if ((e.key === 'Enter' || e.key === ' ') && e.target.getAttribute('role') === 'button') {
        const action = e.target.getAttribute('data-action');
        if (action === 'goto-step') {
          e.preventDefault();
          const stepNum = Number(e.target.getAttribute('data-step'));
          live.activeStep = stepNum;
          render(currentStory, live);
        }
      }
    });

    root.addEventListener('input', function (e) {
      if (e.target && e.target.id === 'rt-approver-name') {
        live.approverName = e.target.value;
        if (live.approverError && live.approverName.trim()) {
          live.approverError = '';
          const errEl = root.querySelector('.rt-field-error');
          if (errEl) errEl.remove();
          e.target.classList.remove('is-invalid');
        }
      }
    });
  }

  /* ------------------------------------------------------------------------
     Bootstrap
     ------------------------------------------------------------------------ */
  async function init() {
    clearTimers();
    try {
      currentStory = await api.story();
      live.activeStep = deriveStoryStep(currentStory);
      render(currentStory, live);
    } catch (err) {
      currentStory = deepClone(FIXTURES.state_offline);
      live.activeStep = 1;
      live.job = {
        kind: 'load',
        status: 'error',
        error: err && err.message ? err.message : 'Could not connect to /api/story.',
        retryFn: init,
      };
      render(currentStory, live);
    }
  }

  // Expose minimal debugging hooks for reviewers verifying individual fixture payloads
  window.RedTag = {
    api: api,
    render: render,
    fixtures: FIXTURES,
    loadPreset: loadPreset,
    getMock: function () {
      return MOCK;
    },
    setMock: function (val) {
      MOCK = Boolean(val);
    },
  };

  document.addEventListener('DOMContentLoaded', function () {
    attachEvents();
    init();
  });
})();
