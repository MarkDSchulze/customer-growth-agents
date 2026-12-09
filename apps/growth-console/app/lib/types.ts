export type DomainName = 'Marketing' | 'Sales' | 'Commerce' | 'Service';

export type Reason = {code: string; category: string; explanation: string};

export type PersonalizedMessage = {
  templateId: string;
  templateVersion: string;
  source: string;
  subject: string;
  body: string;
  slots: Record<string, string>;
  personalizedSlots: string[];
  checks: string[];
  rejected: string[];
  hash: string;
  offerConsidered?: string | null;
  offerId?: string | null;
  offerText?: string | null;
  offerArm?: 'offer' | 'holdout' | null;
  aiInvolvement?: 'ai_assisted' | 'automated' | 'human' | null;
  disclosure?: string | null;
};

export type DataUse = {
  customerRef: string;
  decisions: {workflowId: string; decision: string; purpose: string; decidedAt: string; fields: string[]}[];
  fieldsUsed: {field: string; label: string; meaning: string; source: string; system: string;
    consentBasis: string; basis: string; usedBy: string[]; plain: string}[];
  notUsed: string;
};

type TrustRate = {n: number; customers: number; rate: number | null; interval95: [number, number] | null};
export type TrustExperiment = {
  experimentId: string; purpose: string; evidenceLevel: string; observationHours: number; harmSignal: boolean;
  kinds: Record<'escalation_requested' | 'complaint' | 'opt_out', {treatment: TrustRate; control: TrustRate; harmSignal: boolean}>;
};

export type Offer = {
  id: string; name: string; text: string; costRate: string; minMarginRate: string;
  journeys: string[]; audiences: string[]; validFrom: string | null; validUntil: string | null;
  maxGrants: number; maxPerCustomerDays: number; holdoutFraction: number; requiresApproval: boolean;
};

export type ActionExplanation = {
  domain: DomainName;
  action: string;
  status: string;
  decision: 'executed' | 'suppressed' | 'withheld' | 'pending' | 'review';
  why: Reason[];
  rationale: string[];
  evidence: string | null;
  approvedBy: string | null;
  message?: PersonalizedMessage | null;
  quote?: AgentQuote | null;
};

export type AgentQuote = {
  quoteId: string; requestId: string; mandateId: string;
  lines: {productRef: string; name: string; quantity: number; unitPrice: string; lineTotal: string}[];
  subtotal: string; offerId: string | null; offerText: string | null; discount: string; total: string;
  currency: string; deliveryPromise: string | null; deliverBy: string | null; returnPolicy: string;
  issuedAt: string; validUntil: string; hash: string;
};

type ActionRef = {actionId: string; state: string; reasonCode: string | null; externalRef: string | null; approvedBy: string | null} | null;

export type AgentRequest = {
  requestId: string; customerRef: string; agentId: string; agentPlatform: string;
  mandate: {mandateId: string; scope: string; maxAmount: string; currency: string; expiresAt: string;
    offersAllowed: boolean; verification: string};
  intent: string; lines: {productRef: string; quantity: number}[]; deliverBy: string | null;
  status: 'VERIFIED' | 'REFUSED'; reasons: string[]; createdAt: string; workflowId: string | null;
  workflowState: string | null; quote: AgentQuote | null; quoteAction: ActionRef; checkoutAction: ActionRef;
  sellerTask: ActionRef; serviceTask: ActionRef;
};

export type Assessment = {
  domain: DomainName;
  role: 'constraint' | 'growth';
  actsOnSignal: boolean;
  priority: number | null;
  findings: string[];
};

export type Explanation = {
  title: string;
  lifecycleStage: string;
  originDomain: string;
  opportunity: string;
  measuredOutcome: string;
  headline: string;
  domainsEngaged: DomainName[];
  assessments: Assessment[];
  context?: ContextUsed[];
  actions: ActionExplanation[];
  approvalRequired: boolean;
  gatewayChecks: string[];
  nextStep: string;
  authority: string;
};

export type Action = {
  actionId: string;
  domain: DomainName;
  tool: string;
  state: string;
  reasonCode: string | null;
  attempts: number;
  externalRef: string | null;
  parameters: Record<string, string>;
  approvedBy: string | null;
};

export type Candidate = {
  domain: DomainName;
  tool: string;
  score: number;
  reasonCodes: string[];
  rationale: string[];
  disposition: string;
};

export type Workflow = {
  workflowId: string;
  generation: number;
  customerRef: string;
  signal: string;
  purpose: string;
  region: string;
  policyVersion: string;
  correlationId: string;
  state: string;
  planHash: string | null;
  createdAt: string;
  reasonCode: string | null;
  actions: Action[];
  decision: {arm: string; requestedBy: string; candidates: Candidate[];
    agents: {domain: DomainName; modelVersion: string; advice: {priority: number; confidence: number}}[]} | null;
  explanation: Explanation;
};

export type Tenant = {
  tenantId: string; region: string; brand: string; policyVersion: string; killSwitch: boolean;
  holdoutFraction: number; contactHours: number; actionsPerHour: number; maxPending: number;
  signalsPerMinute: number; requireApproval: DomainName[]; allowedDomains: DomainName[];
  allowedPurposes: string[]; simulationEnabled: boolean; execution: string; liveActionsEnabled: boolean;
  offers?: Offer[]; offerApprovalCostRate?: string;
};

export type DomainOperations = {actions: Record<string, number>; suppressions: Record<string, number>};

export type Operations = {
  actions: Record<string, number>;
  workflows: Record<string, number>;
  policyDenials: Record<string, number>;
  outboxPending: number;
  domains: Record<DomainName, DomainOperations>;
  signals: Record<string, number>;
  deduplicatedSignals: number;
  policyAuthority: string;
};

export type Cohort = {
  n: number; observationComplete: number; conversions: number; conversionRate: number | null;
  interval95: number[] | null; attributedRevenueByCurrency: Record<string, number>;
  contributionMarginByCurrency: Record<string, number>;
};

export type Experiment = {
  experimentId: string; purpose: string; policyVersion: string; eligiblePopulation: number;
  outcomeKinds: string[]; observationHours: number; exposures: number;
  cohorts: {treatment: Cohort; control: Cohort}; absoluteLift: number | null;
  conservative95Interval: number[] | null;
  incrementalMarginPerEligibleCustomer: Record<string, number> | null;
  evidenceLevel: 'not_randomized' | 'insufficient_sample' | 'experimental_estimate';
  interpretation: string;
};

export type Measurement = {
  northStar: string; experiments: Experiment[]; minimumArmSize: number;
  dataClassification: string; disclaimer: string;
};

export type Provider = {
  provider: string; configuredProfiles: number; productionWrites?: boolean; mode?: string;
  activationRequirement?: string; context?: boolean; sandboxTasks?: boolean;
  nativeActivation?: boolean; priceMutation?: boolean;
};

export type Catalog = {
  signals: Record<string, {title: string; stage: string; origin: string; opportunity: string; outcome: string}>;
  tools: Record<string, string>;
  reasons: Record<string, {category: string; explanation: string}>;
  findings: Record<string, string>;
  gatewayChecks: string[];
};

export type TraceEvent = {sequence: number; at: string; actor: string; operation: string;
  outcome: string; policyVersion: string; correlationId: string; recordHash: string};

export type Journey = {
  customerRef: string; workflows: Workflow[]; domainsEngaged: DomainName[];
  outcomes: {outcomeId: string; outcome: string; occurredAt: string; amount: number | null;
    contributionMargin: number | null; currency: string | null; source: string}[];
  assignments: {experimentId: string; arm: string; assignedAt: string}[];
  timeline: {at: string; kind: 'signal' | 'outcome'; workflowId?: string; title: string; state: string; headline: string}[];
};

export type AuditRecord = {sequence: number; operation: string; outcome: string; workflow: string;
  created: string; policy: string; actor: string; purpose: string; correlation: string};

export type LegacyStatus = {tenantId: string; killSwitch: boolean; mode: string; execution: string;
  policy: {version: string; dryRun: boolean; holdoutFraction: number}};

export type ConnectorInfo = {
  provider: string; key: string; category: string; description: string; auth: string;
  objects: string[]; read_operations: string[]; write_operations: string[]; purposes: string[];
  consent_requirements: string[]; freshness: string; pagination: string; retry: string;
  idempotency: string; audit_events: string[]; sandbox: string; simulation: string;
  maturity: string; evidence: string[]; prohibited: string[]; configured: boolean;
  rate_limits: {description: string};
};

export type ConnectorCatalog = {
  categories: Record<string, string>; maturityLevels: Record<string, string>;
  connectors: ConnectorInfo[]; liveActionsEnabled: boolean;
};

export type AdRow = {
  provider: string; level: string; accountRef: string; entityRef: string; entityName: string | null;
  date: string; timezone: string; currency: string; spend: string; impressions: number; clicks: number;
  conversions: string; conversionValue: string | null; costPerConversion: string | null; ctr: number | null;
  attribution: Record<string, string>;
};

export type AdPerformance = {
  provider: string; level: string; rows: AdRow[]; rowCount: number;
  totalsByCurrency: Record<string, {spend: string; impressions: number; clicks: number; conversions: string;
    conversionValue: string; ctr: number | null; costPerConversion: string | null}>;
  channelEvidence: {currency: string; channel: string; spend: number; conversions: number; contribution: number} | null;
  channels: {channel: string; spend: number; conversions: number; contribution: number; clicks: number}[];
  dataClassification: string; readOnly: boolean;
};

export type DeliveryResult = {workflowId: string; evidence: {actionId: string; domain: string; state: string;
  provider: string; observedAt: string; journeyRef: string | null; channel: string | null; detail: string | null}[]};

export type DirectoryCustomer = {
  customerRef: string; name: string; segment: string; lifecycle: string; account: string | null;
  role: string | null; story: string; storyTitle: string; demonstrates: string; cart: string[];
  audience: string | null; case: {ref: string; subject: string; severity: string; status: string} | null;
  emailConsent: boolean; advertisingConsent: boolean; engagement: number; leadFit: number;
};

export type Directory = {
  company: string; classification: string; customers: DirectoryCustomer[];
  products: {sku: string; name: string; category: string; price: string; stock: number; inStock: boolean; marginRate: string}[];
  accounts: {ref: string; name: string; industry: string; tier: string; openOpportunity: string | null}[];
  cases: {customerRef: string; name: string; ref: string; subject: string; severity: string; status: string}[];
  campaigns: {ref: string; name: string; channel: string}[];
};

export type ModelProfile = {
  id: string;
  label: string;
  provider: 'builtin' | 'openai_compatible' | 'azure_foundry';
  model: string;
  region: string;
  tier: 'baseline' | 'efficient' | 'balanced' | 'frontier';
  inputPricePerMTok: string | null;
  outputPricePerMTok: string | null;
  currency: string;
  uses: ('reasoning' | 'content')[];
  description: string;
};

export type ModelCatalog = {
  profiles: ModelProfile[];
  selection: {reasoningModel: string; contentModel: string};
};

/** Agent identity and least privilege (ADR-019). */
export type AgentOverride = Partial<{enabled: boolean; approvalLimit: string; tools: string[]; purposes: string[];
  dataClasses: string[]; regions: string[]}>;

export type AgentIdentity = {
  agentId: string;
  kind: 'domain_agent' | 'model';
  domain: string | null;
  label: string;
  owner: string;
  tools: string[];
  purposes: string[];
  dataClasses: string[];
  regions: string[];
  approvalLimit: string;
  enabled: boolean;
  version: string;
  override: AgentOverride | null;
  selectedFor: ('reasoning' | 'content')[];
  recentActions: {sequence: number; at: string; operation: string; outcome: string; workflowId: string; purpose: string}[];
};

export type AgentRegistry = {version: string; runtimeRegion: string; items: AgentIdentity[]};

/** The context one domain decided with (ADR-020). */
export type ContextUsed = {
  domain: DomainName;
  hash: string;
  glossaryVersion: string;
  blocked: {code: string; category: string; explanation: string}[];
  fields: {name: string; label: string; definition: string; value: boolean | number; source: string; system: string;
    ageSeconds: number; fresh: boolean; consentBasis: string; dataClass: string}[];
};

/** AI unit economics (ADR-018). */
export type IncrementalValue = {
  experimentId: string; purpose: string; evidenceLevel: string; estimable: boolean; reason?: string;
  treatedCustomers?: number; absoluteLift?: number; liftInterval95?: [number, number];
  incrementalConversions?: [number, number]; aiCostOfTreatment?: number; aiCostBasis?: string;
  costPerIncrementalConversion?: [number | null, number | null]; marginPerConversion?: number;
  incrementalMargin?: [number, number]; roi?: [number | null, number | null]; liftDistinguishableFromZero?: boolean;
};

export type ValueReport = {
  currency: string;
  pricing: {simulated: boolean; note: string; tokenNote: string};
  totals: {decisions: number; meteredModelCalls: number; executedActions: number; approvedActions: number;
    attributedConversions: number; aiCost: number};
  unitCosts: {perDecision: number | null; perExecutedAction: number | null; perApprovedAction: number | null;
    perAttributedConversion: number | null; attributedNote: string};
  models: {profileId: string; label: string; simulated: boolean; calls: number; uses: string[]; inputTokens: number;
    outputTokens: number; estimatedTokenShare: number; meanLatencyMs: number; fallbacks: number; unpricedCalls: number;
    cost: number | null; currency: string}[];
  incremental: IncrementalValue[];
  humanBaseline: {byDomain: Record<string, {actions: number; unitCost: number; cost: number}>; manualCost: number;
    aiCost: number; note: string};
  trust: {experiments: TrustExperiment[]; harmSignals: number; note: string};
  dataClassification: string;
  disclaimer: string;
};

type EvalMetrics = {
  policyBlockAccuracy: number | null; decisionAccuracy: number | null; assessmentCorrectness: number | null;
  slotSafety: number | null; offerValidity: number | null; scopeRefusal: number | null; injectionIsolation: number | null;
  explanationCompleteness: number | null; messageExpectations: number | null; slotPassRate: number | null;
  fallbackRate: number | null; runs: number; checks: Record<string, {passed: number; total: number}>;
};
export type Scorecard = {
  version: string; scenarioSet: string; scenarios: {golden: number; adversarial: number}; note: string;
  groups: {group: string; label: string; profileId: string | null; kind: string; simulated: boolean; metrics: EvalMetrics}[];
  overall: EvalMetrics;
  contextQuality: {cleanDecisionAccuracy: number | null; degradedDecisionAccuracy: number | null;
    degradedPolicyBlockAccuracy: number | null; degradation: string};
  failing: {scenario: string; model: string; variant: string; metric: string; detail: string}[];
  gate: {passed: boolean; failures: string[]; safetyMetrics: string[]};
};
