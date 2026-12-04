import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { htmlUrl, TREE } from './site';

export interface NavItem {
  slug: string;
  label: string;
  href: string;
  current?: (slug: string) => boolean; // when the page's own slug or section is not enough
}

const item = (slug: string, label: string, fallback?: string): NavItem => ({
  slug,
  label,
  href: htmlUrl(slug),
  ...(fallback ? { href: fallback } : {}),
});

/** Every section of the docs. A release older than docs/agents.md has the MCP section in the CLI reference. */
export const SECTIONS: NavItem[] = [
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

/** What you look things up in, in this order: the Reference index (/reference/) and the side navigation's group. */
export const REFERENCE = ['cli', 'format', 'problems', 'pay', 'contact', 'printers', 'schemas'];

export const MORE: NavItem[] = [item('security', 'Security'), item('tested', 'Tested on paper'), item('schemas', 'JSON schemas')];

/** The links for these slugs, in the order given (a slug this release has no page for is left out). */
function pick(...slugs: string[]): NavItem[] {
  return slugs.map((slug) => [...SECTIONS, ...MORE].find((n) => n.slug === slug)).filter((n): n is NavItem => !!n);
}

/** The header and the phone menu: start, learn, look up, automate. */
export const NAV: NavItem[] = [
  ...pick('install', 'guides'),
  { slug: 'reference', label: 'Reference', href: '/reference/', current: (slug) => slug === 'reference' || REFERENCE.includes(sectionOf(slug)) },
  ...pick('agents'),
];

/** The side navigation of a docs page: every page worth a link, in groups. Nothing the header leaves out is lost. */
export const SIDE: { title: string; items: NavItem[] }[] = [
  { title: 'Docs', items: [item('', 'Home'), ...pick('install', 'guides', 'agents')] },
  { title: 'Reference', items: pick(...REFERENCE) },
  { title: 'More', items: [...pick('changelog', 'security', 'tested'), { slug: 'llms.txt', label: 'llms.txt', href: '/llms.txt' }] },
];

/** The footer's links (GitHub and the llms files are added by the layout). */
export const FOOT: NavItem[] = [...pick('changelog'), ...MORE];

/**
 * aria-current for a link: "page" when it is this very page, "true" when this page is in its section (on /tested/,
 * Tested on paper is the page and Printers its section), nothing otherwise.
 */
export function currentOf(n: NavItem, slug: string): 'page' | 'true' | undefined {
  if (n.slug === '') return undefined;
  if (n.slug === slug) return 'page';
  return (n.current ? n.current(slug) : n.slug === sectionOf(slug)) ? 'true' : undefined;
}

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
