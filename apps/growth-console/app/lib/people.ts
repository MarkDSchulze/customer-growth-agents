import type {Workspace} from './api';
import type {DirectoryCustomer} from './types';

/** Display name from the synthetic source directory; falls back to the opaque reference. */
export function person(data: Workspace, ref: string): DirectoryCustomer | undefined {
  return data.directory?.customers.find(c => c.customerRef === ref);
}

export function nameOf(data: Workspace, ref: string): string {
  return person(data, ref)?.name ?? ref;
}

export function productName(data: Workspace, sku: string): string {
  return data.directory?.products.find(p => p.sku === sku)?.name ?? sku;
}
