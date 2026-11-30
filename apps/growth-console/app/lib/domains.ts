import {Megaphone, MessageCircle, ShoppingBag, Target, Users, type LucideIcon} from 'lucide-react';
import type {DomainName} from './types';

export type DomainInfo = {
  name: DomainName;
  icon: LucideIcon;
  color: string;
  mission: string;
  signals: string[];
  tool: string;
  toolLabel: string;
  purposes: string[];
  controls: string[];
  outcomes: string[];
  limits: string[];
};

// Mirrors the implemented planners, tools and gateway checks in src/growth/enterprise.
export const DOMAINS: DomainInfo[] = [
  {
    name: 'Marketing', icon: Megaphone, color: 'violet',
    mission: 'Develops demand, nurtures prospects and retains customers through approved lifecycle journeys.',
    signals: ['cart_abandoned', 'lead_submitted', 'case_resolved', 'order_fulfilled'],
    tool: 'trigger_approved_journey', toolLabel: 'Approved journeys: cart recovery, lead nurture, service retention',
    purposes: ['cart_recovery', 'lead_qualification', 'service_recovery', 'commerce_personalization'],
    controls: ['Email consent', 'Critical service case suppression', 'Contact-frequency cap', 'Approved journey templates only'],
    outcomes: ['Cart recovery', 'Lead conversion', 'Retention'],
    limits: ['No free-form or live outbound messaging', 'Campaign planning is roadmap'],
  },
  {
    name: 'Advertising', icon: Target, color: 'orange',
    mission: 'Qualifies paid-media audiences under dedicated advertising consent and human approval.',
    signals: ['audience_requested'],
    tool: 'activate_approved_audience', toolLabel: 'Approved audience membership',
    purposes: ['audience_activation'],
    controls: ['Dedicated advertising consent', 'Human approval (default)', 'Critical service case suppression', 'No spend endpoint'],
    outcomes: ['Qualified acquisition', 'Audience conversion'],
    limits: ['Budget drafts are descriptive only', 'No autonomous spend or bid changes', 'Native platform activation requires an approved bridge'],
  },
  {
    name: 'Sales', icon: Users, color: 'blue',
    mission: 'Qualifies leads, prioritizes seller attention and routes follow-up without touching the pipeline.',
    signals: ['lead_submitted', 'product_interest'],
    tool: 'create_seller_task', toolLabel: 'Internal seller follow-up task',
    purposes: ['lead_qualification', 'commerce_personalization'],
    controls: ['Qualification score of 60 or more', 'Duplicate task check', 'Critical service case suppression'],
    outcomes: ['Lead conversion', 'Seller productivity'],
    limits: ['Opportunity stage, amount or forecast mutation', 'CRM owner assignment (routing is a recommendation)'],
  },
  {
    name: 'Commerce', icon: ShoppingBag, color: 'teal',
    mission: 'Turns purchase intent into eligible recommendations using authoritative order, inventory and price context.',
    signals: ['cart_abandoned', 'product_interest'],
    tool: 'publish_product_recommendation', toolLabel: 'Eligible product recommendation',
    purposes: ['cart_recovery', 'commerce_personalization'],
    controls: ['Order status', 'Inventory and entitlement', 'Price freshness', 'Critical service case suppression'],
    outcomes: ['Cart recovery', 'Conversion', 'Order value'],
    limits: ['No price, discount or order mutation'],
  },
  {
    name: 'Service', icon: MessageCircle, color: 'pink',
    mission: 'Protects the relationship: prioritizes recovery and suppresses promotion while critical cases are open.',
    signals: ['service_risk', 'case_resolved', 'order_fulfilled'],
    tool: 'create_service_recovery_task', toolLabel: 'Internal service recovery task',
    purposes: ['service_recovery', 'commerce_personalization'],
    controls: ['Case severity from the service system', 'Recovery confirmation before retention', 'Never withheld for holdout'],
    outcomes: ['Resolution', 'Retention', 'Churn prevention'],
    limits: ['Creating or closing cases (the service platform owns case records)'],
  },
];

export const domain = (name: string) => DOMAINS.find(d => d.name === name) ?? DOMAINS[0];
