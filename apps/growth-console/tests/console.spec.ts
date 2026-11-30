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

async function connect(page: Page) {
  await page.goto('/');
  await page.getByLabel('Local access token').fill(token());
  await page.getByRole('button', {name: 'Connect workspace'}).click();
  await expect(page.getByText('Policy controls active')).toBeVisible();
}

test.describe.configure({mode: 'serial'});

test('business stakeholder follows the flagship journey from overview to explanation', async ({page}) => {
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  await connect(page);
  await expect(page.getByRole('heading', {name: 'Enterprise overview'})).toBeVisible();
  await page.getByRole('button', {name: 'Run cross-domain demo'}).first().click();
  await expect(page.getByRole('button', {name: 'Open Service workspace'})).toBeVisible();
  await expect(page.getByRole('button', {name: /Inspect cust-enterprise-004 Abandoned cart/})).toBeVisible();
  await accessible(page);
  await page.screenshot({path: 'test-results/overview.png', fullPage: true});

  // Service risk suppresses a cart promotion for the same customer, explained in plain language.
  await page.getByRole('button', {name: /Inspect cust-enterprise-004 Abandoned cart/}).click();
  const detail = page.getByRole('region', {name: 'Workflow details'});
  await expect(detail.getByText('Suppressed: An unresolved critical service case suppresses promotional activity', {exact: false}).first()).toBeVisible();
  await expect(detail.getByText('Critical service case open')).toBeVisible();
  await expect(detail.locator('.assessment')).toHaveCount(5);
  await detail.getByRole('button', {name: 'Customer journey'}).click();
  await expect(page.getByRole('heading', {name: 'Customer journeys'})).toBeVisible();
  await expect(page.getByText('Outcome: retention renewed')).toBeVisible();
  await page.getByRole('button', {name: 'Close workflow details'}).click();
  await expect(detail).not.toBeVisible();
  expect(errors).toEqual([]);
});

test('operator approves advertising, inspects trace and manages the kill switch', async ({page}) => {
  await connect(page);
  await page.getByRole('button', {name: 'Run cross-domain demo'}).first().click();
  await nav(page, 'Workflows').click();
  await page.getByLabel('Workflow status', {exact: true}).selectOption('APPROVAL_PENDING');
  await expect(page.getByRole('button', {name: /Inspect cust-enterprise-000/})).toHaveCount(0);
  await page.getByRole('button', {name: 'Inspect cust-enterprise-002 Audience activation request'}).click();
  const detail = page.getByRole('region', {name: 'Workflow details'});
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

  await nav(page, 'Governance').click();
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

test('five domain workspaces, measurement honesty and integrations', async ({page}) => {
  await connect(page);
  await page.getByRole('button', {name: 'Run cross-domain demo'}).first().click();
  await expect(page.getByRole('button', {name: 'Open Sales workspace'})).toBeVisible();
  for (const name of ['Marketing', 'Advertising', 'Sales', 'Commerce', 'Service']) {
    await nav(page, name).click();
    await expect(page.getByRole('heading', {name: `${name} workspace`})).toBeVisible();
    await expect(page.getByRole('heading', {name: `${name} opportunities and decisions`})).toBeVisible();
  }
  await nav(page, 'Sales').click();
  await expect(page.getByText('Priority A lead (score 80+) · Route to strategic account team', {exact: false}).first()).toBeVisible();
  await expect(page.getByText('Lead score is below the qualification threshold', {exact: false}).first()).toBeVisible();
  await nav(page, 'Advertising').click();
  await page.getByRole('button', {name: 'Load reporting'}).click();
  await expect(page.getByText('Synthetic reporting for development. Not real media performance.')).toBeVisible();
  await expect(page.getByRole('cell', {name: 'search-brand'})).toBeVisible();
  await page.getByRole('button', {name: 'Draft allocation'}).click();
  await expect(page.getByText('Execution supported: no.', {exact: false})).toBeVisible();
  await expect(page.getByText('approximated by reported conversion value', {exact: false})).toBeVisible();
  await accessible(page);
  await nav(page, 'Measurement').click();
  await expect(page.getByText('Attributed revenue is not incremental revenue.', {exact: false})).toBeVisible();
  await expect(page.getByText('Not randomized').first()).toBeVisible();
  await accessible(page);
  await nav(page, 'Integrations').click();
  for (const category of ['AI model and agent runtimes', 'CRM and Sales', 'Customer identity and CDP',
    'Marketing automation and journey execution', 'Advertising and media intelligence', 'Commerce',
    'ERP, OMS, product and inventory context', 'Analytics and measurement'])
    await expect(page.getByRole('heading', {name: category, exact: true})).toBeVisible();
  for (const provider of ['Salesforce', 'Adobe Experience Platform', 'Shopify', 'Adobe Journey Optimizer',
    'Google Ads', 'Microsoft Foundry', 'Microsoft Dynamics 365', 'Meta Marketing API', 'LinkedIn Marketing API'])
    await expect(page.locator('.connector-row strong', {hasText: provider}).first()).toBeVisible();
  await expect(page.locator('.connector-row', {hasText: 'Braze'}).getByText('interface defined')).toBeVisible();
  await expect(page.getByText('sandbox validated', {exact: true})).toHaveCount(1); // definition only
  await page.locator('.connector-row', {hasText: 'Microsoft Dynamics 365'}).getByText('Contract details').click();
  await expect(page.getByText('Opportunity, forecast or pipeline mutation')).toBeVisible();
  await accessible(page);
  await page.screenshot({path: 'test-results/integrations.png', fullPage: true});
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
  await page.getByLabel('Local access token').fill(token());
  await page.getByRole('button', {name: 'Connect workspace'}).click();
  await page.getByRole('button', {name: 'Run cross-domain demo'}).first().click();
  await expect(page.getByRole('button', {name: 'Open Service workspace'})).toBeVisible();
  await page.getByRole('button', {name: /Inspect cust-enterprise-004 Abandoned cart/}).click();
  await expect(page.getByRole('region', {name: 'Workflow details'})).toBeVisible();
  await page.screenshot({path: 'test-results/mobile.png', fullPage: true});
  const overflowing = await page.evaluate(() => Array.from(document.querySelectorAll('body *'))
    .filter(e => e.getBoundingClientRect().right > innerWidth + 1)
    .map(e => `${e.tagName}.${(e as HTMLElement).className}`).slice(0, 10));
  expect(overflowing).toEqual([]);
});
