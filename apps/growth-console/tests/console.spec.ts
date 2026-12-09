import AxeBuilder from '@axe-core/playwright';
import {test, expect, type Page} from '@playwright/test';
import {execFileSync} from 'node:child_process';
import {resolve} from 'node:path';

const root = resolve('../..');
const token = () => execFileSync(resolve(root, '.venv/bin/python'), ['scripts/mint_token.py'], {cwd: root, encoding: 'utf8'}).trim();
const nav = (page: Page, name: string) => page.getByRole('navigation', {name: 'Main navigation'}).getByRole('button', {name, exact: true});

async function accessible(page: Page) {
  const result = await new AxeBuilder({page}).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
  expect(result.violations.map(v => ({id: v.id, nodes: v.nodes.map(n => n.target)}))).toEqual([]);
}

async function seeded(page: Page) {
  await connect(page);
  const run = page.getByRole('button', {name: /Run cross-domain demo|Seeding synthetic enterprise/}).first();
  await run.click();
  await expect(page.getByRole('button', {name: 'Run cross-domain demo'}).first()).toBeEnabled({timeout: 60000});
  await expect(page.getByRole('heading', {name: 'Scenario library'})).toBeVisible();
}

async function inspect(page: Page, who: string) {
  await nav(page, 'Workflows').click();
  await page.getByLabel('Search').fill(who.split(' ')[0]);
  await page.getByRole('button', {name: `Inspect ${who}`, exact: true}).click();
  return page.getByRole('region', {name: 'Workflow details'});
}

async function connect(page: Page) {
  await page.goto('/');
  await page.getByLabel('Local access token').fill(token());
  await page.getByRole('button', {name: 'Connect workspace'}).click();
  await expect(page.getByText('Policy controls active')).toBeVisible();
}

test.describe.configure({mode: 'serial', timeout: 120000});

test('business stakeholder sees the proposition and the flagship service-aware journey', async ({page}) => {
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  await seeded(page);
  await expect(page.getByRole('heading', {name: 'How Growth OS decides'})).toBeVisible();
  for (const pillar of ['Deterministic rules', 'AI agent reasoning', 'Orchestration', 'People'])
    await expect(page.locator('.pillar .kicker', {hasText: pillar})).toBeVisible();
  await expect(page.getByText(/Policy settled \d+ of \d+ signals automatically/)).toBeVisible();
  await expect(page.getByRole('figure', {name: 'Signals by lifecycle stage'}).locator('.bar-name', {hasText: 'Fulfillment and onboarding'})).toBeVisible();
  await accessible(page);
  await page.screenshot({path: 'test-results/overview.png', fullPage: true});

  // Flagship counterexample: the open critical case suppresses Daniel's cart promotion.
  const detail = await inspect(page, 'Daniel Okafor Abandoned cart');
  await expect(detail.getByRole('heading', {name: 'Abandoned cart · Daniel Okafor'})).toBeVisible();
  await expect(detail.getByRole('list', {name: 'Decision flow'}).getByText('Suppressed: open critical case')).toBeVisible();
  await expect(detail.getByText('Critical service case open')).toBeVisible();
  await expect(detail.locator('.assessment')).toHaveCount(4);
  await page.screenshot({path: 'test-results/flagship-suppressed.png', fullPage: true});
  await detail.getByRole('button', {name: 'Customer journey'}).click();
  await expect(page.getByRole('heading', {name: 'Customer journeys'})).toBeVisible();
  await expect(page.getByText('Outcome: retention renewed')).toBeVisible();
  await page.getByRole('button', {name: 'Close workflow details'}).click();

  // Flagship positive path: Maya's cart is recovered and the order is measured.
  const maya = await inspect(page, 'Maya Chen Abandoned cart');
  await expect(maya.getByText('2 governed action(s) executed').first()).toBeVisible();
  await expect(maya.getByRole('list', {name: 'Decision flow'}).getByText('order placed')).toBeVisible();
  // The journey carries a personalized message inside the approved template.
  const message = maya.getByRole('figure', {name: 'Personalized message'});
  await expect(message).toBeVisible();
  await expect(message.getByText(/template cart-recovery-v1/)).toBeVisible();
  await expect(message.getByText('Hi {{firstName}},')).toBeVisible();
  await message.scrollIntoViewIfNeeded();
  await page.screenshot({path: 'test-results/personalized-message.png'});
  expect(errors).toEqual([]);
});

test('operator approves advertising, checks delivery, inspects trace and uses the kill switch', async ({page}) => {
  await seeded(page);
  await nav(page, 'Workflows').click();
  await page.getByLabel('Workflow status', {exact: true}).selectOption('APPROVAL_PENDING');
  await expect(page.getByRole('button', {name: /Inspect Maya Chen/})).toHaveCount(0);
  await page.getByRole('button', {name: 'Inspect Noah Williams Audience activation request'}).click();
  const detail = page.getByRole('region', {name: 'Workflow details'});
  await expect(detail.getByRole('list', {name: 'Decision flow'}).getByText('Waiting for an administrator')).toBeVisible();
  await detail.getByRole('button', {name: 'Approve bound plan and recheck'}).click();
  await expect(detail.getByText('Executed; adapter receipt recorded')).toBeVisible();
  await expect(detail.getByText(/Approved by local-operator/)).toBeVisible();
  await detail.getByRole('button', {name: 'Check delivery evidence'}).click();
  await expect(detail.getByText('Simulated acceptance only; this is not evidence of delivery to a customer.')).toBeVisible();
  await detail.getByText(/Operator trace/).click();
  await expect(detail.getByText('approval.decision')).toBeVisible();
  await expect(detail.getByText('action.delivery')).toBeVisible();
  await accessible(page);
  await page.screenshot({path: 'test-results/workflow.png', fullPage: true});

  // Northline's agent order still waits for approval, so the menu item carries a count badge.
  await page.getByRole('navigation', {name: 'Main navigation'}).getByRole('button', {name: /^Governance/}).click();
  const offers = page.getByRole('region', {name: 'Approved offers'});
  await expect(offers.getByText('TRAIL10', {exact: true})).toBeVisible();
  await expect(offers.getByText('Take 10% off your cart with code TRAIL10 at checkout.', {exact: false})).toBeVisible();
  await page.getByRole('button', {name: 'Pause all tenant actions'}).click();
  await page.getByRole('button', {name: 'Pause actions', exact: true}).click();
  await expect(page.getByText('Outbound actions paused').first()).toBeVisible();
  await page.getByRole('button', {name: 'Resume tenant actions'}).click();
  await page.getByRole('button', {name: 'Resume actions', exact: true}).click();
  await expect(page.getByText('Policy controls active').first()).toBeVisible();
  await nav(page, 'Audit').click();
  await expect(page.getByRole('heading', {name: 'Correlated audit trail'})).toBeVisible();
  await expect(page.getByRole('cell', {name: 'approval.decision'}).first()).toBeVisible();
});

test('four distinct domain workspaces, measurement honesty and integrations', async ({page}) => {
  await seeded(page);
  await nav(page, 'Marketing').click();
  await expect(page.getByRole('heading', {name: 'Segments and lifecycle engagement'})).toBeVisible();
  await expect(page.getByRole('figure', {name: 'Executed journeys by template'})).toBeVisible();
  await accessible(page);
  await page.screenshot({path: 'test-results/marketing.png', fullPage: true});

  // Paid media is part of Marketing (ADR 011): audiences, read-only reporting and budget drafts.
  await expect(page.getByText('1 of 3 members eligible · 2 excluded by policy')).toBeVisible();
  await expect(page.getByRole('region', {name: 'Paid media audience eligibility: Spring Prospecting'}).getByRole('cell', {name: 'Chloe Dubois', exact: true})).toBeVisible();
  await page.getByRole('button', {name: 'Load reporting'}).click();
  await expect(page.getByText('Synthetic reporting for development. Not real media performance.')).toBeVisible();
  await expect(page.getByRole('cell', {name: 'Display · Broad retargeting'})).toBeVisible();
  await expect(page.getByText(/below 1.5x target · review spend/).first()).toBeVisible();
  await page.getByRole('button', {name: 'Draft allocation'}).click();
  await expect(page.getByText('Execution supported: no.', {exact: false})).toBeVisible();
  await accessible(page);
  await page.screenshot({path: 'test-results/marketing-paid-media.png', fullPage: true});

  await nav(page, 'Sales').click();
  await expect(page.getByRole('heading', {name: 'Lead and account board'})).toBeVisible();
  await expect(page.getByRole('cell', {name: /Granite Peak Engineering/})).toBeVisible();
  await expect(page.getByText('lead converted').first()).toBeVisible();
  await expect(page.getByText('Priority A lead (score 80+) · Route to strategic account team').first()).toBeVisible();
  await page.screenshot({path: 'test-results/sales.png', fullPage: true});

  await nav(page, 'Commerce').click();
  // Agent channel (ADR-015): verified mandates check out; an unverified agent is refused.
  const agents = page.getByRole('region', {name: 'Agent channel'});
  await expect(agents.getByText('Verified').first()).toBeVisible();
  await expect(agents.getByText('Refused')).toBeVisible();
  await expect(agents.getByText('The agent could not prove who it is or who it acts for.')).toBeVisible();
  await expect(agents.getByText('Awaiting approval').or(agents.getByText('awaiting approval')).first()).toBeVisible();
  await page.screenshot({path: 'test-results/agent-channel.png'});
  await expect(page.getByText('out of stock · never recommended')).toBeVisible();
  await expect(page.getByRole('figure', {name: 'Cart recovery funnel'})).toBeVisible();
  await page.screenshot({path: 'test-results/commerce.png', fullPage: true});

  await nav(page, 'Service').click();
  await expect(page.getByRole('heading', {name: 'Service case queue'})).toBeVisible();
  await expect(page.getByText('Tent delivered with a broken pole')).toBeVisible();
  await accessible(page);
  await page.screenshot({path: 'test-results/service.png', fullPage: true});

  await nav(page, 'Measurement').click();
  await expect(page.getByText('Attributed revenue is not incremental revenue.', {exact: false})).toBeVisible();
  await expect(page.getByText('Insufficient sample').first()).toBeVisible();
  await accessible(page);
  await page.screenshot({path: 'test-results/measurement.png', fullPage: true});

  await nav(page, 'Integrations').click();
  for (const category of ['AI model and agent runtimes', 'CRM and Sales', 'Customer identity and CDP',
    'Marketing automation and journey execution', 'Advertising and media intelligence', 'Commerce',
    'ERP, OMS, product and inventory context', 'Analytics and measurement', 'Agent commerce protocols'])
    await expect(page.getByRole('heading', {name: category, exact: true})).toBeVisible();
  await expect(page.locator('.connector-row', {hasText: 'Braze'}).getByText('interface defined')).toBeVisible();
  await page.locator('.connector-row', {hasText: 'Microsoft Dynamics 365'}).getByText('Contract details').click();
  await expect(page.getByText('Opportunity, forecast or pipeline mutation')).toBeVisible();
  // Tenant model choice: reasoning and content models from the approved catalog.
  await expect(page.getByLabel('Reasoning (next best action)')).toHaveValue('sim-frontier');
  await page.getByLabel('Content (message copy in approved templates)').selectOption('deterministic');
  await page.getByRole('button', {name: 'Save selection'}).click();
  await expect(page.getByRole('status').filter({hasText: 'Model selection saved'})).toBeVisible();
  await page.getByRole('heading', {name: 'AI models'}).scrollIntoViewIfNeeded();
  await page.screenshot({path: 'test-results/models.png'});
  await accessible(page);

  await nav(page, 'Recovery v1').click();
  await page.getByRole('button', {name: 'Run v1 recovery demo'}).click();
  await expect(page.getByRole('cell', {name: 'cart-demo-001'})).toBeVisible();
  await expect(page.getByRole('cell', {name: 'open critical case'})).toBeVisible();
});

test('mobile layout and invalid authentication', async ({page}) => {
  await page.setViewportSize({width: 390, height: 844});
  await page.goto('/');
  await page.getByLabel('Local access token').fill('invalid');
  await page.getByRole('button', {name: 'Connect workspace'}).click();
  await expect(page.getByRole('alert').filter({hasText: 'invalid token'})).toBeVisible();
  await seeded(page);
  const detail = await inspect(page, 'Daniel Okafor Abandoned cart');
  await expect(detail).toBeVisible();
  await page.screenshot({path: 'test-results/mobile.png', fullPage: true});
  const overflowing = await page.evaluate(() => Array.from(document.querySelectorAll('body *'))
    .filter(e => e.getBoundingClientRect().right > innerWidth + 1)
    .map(e => `${e.tagName}.${(e as HTMLElement).className}`).slice(0, 10));
  expect(overflowing).toEqual([]);
});

test('agent registry shows scoped identities, attributes actions and switches an agent off', async ({page}) => {
  await seeded(page);
  await nav(page, 'Agents').click();
  await expect(page.getByRole('heading', {name: 'Agent registry', level: 1})).toBeVisible();
  const sales = page.getByTestId('agent-sales-agent');
  await expect(sales.getByText('Sales operations')).toBeVisible();
  await expect(sales.getByText(/create seller task/i)).toBeVisible();
  await expect(page.getByRole('heading', {name: 'Model identities'})).toBeVisible();
  await sales.getByText(/Recent actions \([1-9]/).click();
  await expect(sales.getByRole('list', {name: 'Recent actions by Sales agent'})).toBeVisible();
  await accessible(page);
  await page.screenshot({path: 'test-results/agent-registry.png', fullPage: true});
  await sales.getByRole('button', {name: 'Switch off Sales agent'}).click();
  await expect(page.getByRole('status')).toContainText('Sales agent switched off');
  await expect(sales.getByText('Switched off')).toBeVisible();
  await sales.getByRole('button', {name: 'Switch on Sales agent'}).click();
  await expect(sales.getByText('Active')).toBeVisible();
});

test('workflow detail shows the minimized context each domain used, with provenance', async ({page}) => {
  await seeded(page);
  const detail = await inspect(page, 'Maya Chen Abandoned cart');
  await expect(detail.getByRole('heading', {name: 'Context used'})).toBeVisible();
  const marketing = detail.locator('details.context-bundle').filter({has: page.locator('.domain-chip', {hasText: 'Marketing'})});
  await expect(marketing.getByText('All sources fresh')).toBeVisible();
  await marketing.locator('summary').click();
  const table = detail.getByRole('table', {name: 'Marketing context'});
  await expect(table.getByText('Email consent')).toBeVisible();
  await expect(table.getByRole('row', {name: /^Email consent/}).getByText('consent-platform')).toBeVisible();
  await expect(table.getByText('Recent order')).toHaveCount(0);
  await accessible(page);
  await table.scrollIntoViewIfNeeded();
  await page.screenshot({path: 'test-results/context-panel.png'});
});

test('value view shows metered AI cost and withholds unproven value', async ({page}) => {
  await seeded(page);
  await nav(page, 'Value').click();
  await expect(page.getByRole('heading', {name: 'Value and AI cost', level: 1})).toBeVisible();
  const tiles = page.getByRole('region', {name: 'AI unit costs'});
  await expect(tiles.getByText('Cost per decision')).toBeVisible();
  await expect(tiles.getByText('Attributed, not causal')).toBeVisible();
  await expect(page.getByRole('note')).toContainText('Synthetic price, not a vendor quote.');
  await expect(page.getByText('Simulated frontier model')).toBeVisible();
  // The demo cohort is too small and too recent: no incremental claim is made.
  await expect(page.getByText('Not estimable').first()).toBeVisible();
  await expect(page.getByText('Experimental estimate')).toHaveCount(0);
  await expect(page.getByRole('heading', {name: 'Manual-handling comparison'})).toBeVisible();
  await accessible(page);
  await page.screenshot({path: 'test-results/value.png', fullPage: true});
});

test('messages disclose AI involvement, a person is one step away, and trust sits next to cost', async ({page}) => {
  await seeded(page);
  const detail = await inspect(page, 'Maya Chen Abandoned cart');
  const message = detail.getByRole('figure', {name: 'Personalized message'});
  await expect(message.locator('.message-disclosure')).toContainText('Written with help from AI. Reply PERSON');
  await expect(message.getByText(/AI disclosure · fixed wording/)).toBeVisible();

  await nav(page, 'Customers').click();
  await page.getByLabel('Customer', {exact: true}).selectOption({label: 'Priya Raman'});
  await expect(page.getByText('Customer asked for a person')).toBeVisible();
  const used = page.getByRole('region', {name: 'Data used'});
  await expect(used.getByText('Your email consent, from consent and preferences, used on the basis of your consent.')).toBeVisible();
  await expect(used.getByText(/Contact details are never given to AI models/)).toBeVisible();
  await accessible(page);
  await used.scrollIntoViewIfNeeded();
  await page.screenshot({path: 'test-results/data-used.png'});

  await nav(page, 'Value').click();
  const trust = page.getByRole('region', {name: 'Customer trust'});
  await expect(trust.getByText('No harm signal')).toBeVisible();
  await expect(trust.getByRole('columnheader', {name: 'Asked for a person'})).toBeVisible();
  await accessible(page);
  await trust.scrollIntoViewIfNeeded();
  await page.screenshot({path: 'test-results/trust.png'});
});

test('evals view shows the safety gate, per-model scores and context quality', async ({page}) => {
  await connect(page);
  await nav(page, 'Evals').click();
  await expect(page.getByRole('heading', {name: 'Agent evaluations', level: 1})).toBeVisible();
  const summary = page.getByRole('region', {name: 'Evaluation summary'});
  await expect(summary.getByText('Passed')).toBeVisible();
  await expect(summary.getByText('100.0%').first()).toBeVisible();
  const scores = page.getByRole('region', {name: 'Scores by model'});
  for (const group of ['Deterministic baseline', 'Simulated frontier model', 'Adversarial models', 'Degraded context (baseline)']) {
    await expect(scores.getByRole('row', {name: new RegExp(group.replace(/[()]/g, '\\$&'))})).toBeVisible();
  }
  await expect(page.getByRole('region', {name: 'Failing scenarios'}).getByText('No failing checks.')).toBeVisible();
  await accessible(page);
  await page.screenshot({path: 'test-results/evals.png', fullPage: true});
});
