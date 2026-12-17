import { filterCompareHref, wikiArticleHref } from '../utils/filterDeepLink';

export function PartQuickLinks({
  wikiUrl,
  wikiTitle,
  filterTemplate,
  isGeneric = false,
  showFilterLink = true,
}: {
  wikiUrl?: string | null;
  wikiTitle?: string | null;
  filterTemplate?: string | null;
  /** Generic stand-in models have no SFFWiki article, so the wiki link is never rendered. */
  isGeneric?: boolean;
  /** Compact mode omits the extra filter link when rendered inline inside part rows. */
  showFilterLink?: boolean;
}) {
  const wiki = isGeneric ? null : wikiArticleHref(wikiUrl, wikiTitle);
  const filter = filterCompareHref(filterTemplate);
  if (!wiki && !showFilterLink) return null;
  if (!wiki && !filterTemplate) {
    return (
      <a className="part-wiki-link" href={filter} target="_blank" rel="noopener noreferrer">
        필터 비교 ↗
      </a>
    );
  }
  return (
    <span className="part-quick-links">
      {wiki && (
        <a
          className="part-wiki-link"
          href={wiki}
          target="_blank"
          rel="noopener noreferrer"
          title={wikiTitle ? `${wikiTitle} SFFWiki 문서` : 'SFFWiki 문서'}
        >
          위키 ↗
        </a>
      )}
      {showFilterLink && (
        <a className="part-wiki-link" href={filter} target="_blank" rel="noopener noreferrer">
          필터 비교 ↗
        </a>
      )}
    </span>
  );
}
