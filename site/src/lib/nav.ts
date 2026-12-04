import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { htmlUrl, TREE } from './site';

export interface NavItem {
  slug: string;
  label: string;
  href: string;
}

const item = (slug: string, label: string, fallback?: string): NavItem => ({
  slug,
  label,
  href: htmlUrl(slug),
  ...(fallback ? { href: fallback } : {}),
});

/** The main sections. A release older than docs/agents.md has the MCP section in the CLI reference. */
export const NAV: NavItem[] = [
  item('install', 'Install'),
  item('guides', 'Guides'),
  item('cli', 'CLI'),
  item('format', 'Format'),
  item('printers', 'Printers'),
  existsSync(join(TREE, 'docs/agents.md')) ? item('agents', 'Agents') : item('agents', 'Agents', '/cli/#agents-bobina-mcp'),
  item('pay', 'Pay codes'),
  ...(existsSync(join(TREE, 'docs/contact.md')) ? [item('contact', 'Contact codes')] : []), // releases since contact
  item('problems', 'Problems'),
  item('changelog', 'Changelog'),
];

export const MORE: NavItem[] = [item('security', 'Security'), item('tested', 'Tested on paper'), item('schemas', 'JSON schemas')];

/** The side navigation of a docs page: every page worth a link, in groups. Nothing the header leaves out is lost. */
export const SIDE: { title: string; items: NavItem[] }[] = [
  { title: 'Docs', items: [item('', 'Home'), ...NAV] },
  { title: 'More', items: [...MORE, { slug: 'llms.txt', label: 'llms.txt', href: '/llms.txt' }] },
];

/** The footer's links (GitHub and the llms files are added by the layout). */
export const FOOT: NavItem[] = MORE;

/** Whether a link is the current page or its section. */
export const isCurrent = (n: NavItem, slug: string) => n.slug !== '' && (n.slug === slug || n.slug === sectionOf(slug));

/** Which section a page belongs to (for the "you are here" mark). */
export function sectionOf(slug: string): string {
  const top = slug.split('/')[0];
  if (top === 'tested') return 'printers';
  if (top === 'diagrams') return 'problems';
  if (top === 'mcp') return 'agents';
  return top;
}

/** Short names for page titles where the first heading is long. */
export const SHORT_TITLES: Record<string, string> = {
  cli: 'CLI reference',
  format: 'Document format',
  install: 'Install',
  pay: 'Payment codes',
  problems: 'Problem codes',
  changelog: 'Changelog',
  security: 'Security',
  tested: 'What was tested on paper',
  schemas: 'JSON schemas',
  agents: 'bobina for agents',
  mcp: 'The MCP server',
};
