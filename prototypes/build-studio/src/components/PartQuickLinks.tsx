import { filterCompareHref, wikiArticleHref } from '../utils/filterDeepLink';

export function PartQuickLinks({
  wikiUrl,
  wikiTitle,
  filterTemplate,
}: {
  wikiUrl?: string | null;
  wikiTitle?: string | null;
  filterTemplate?: string | null;
}) {
  const wiki = wikiArticleHref(wikiUrl, wikiTitle);
  const filter = filterCompareHref(filterTemplate);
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
      <a className="part-wiki-link" href={filter} target="_blank" rel="noopener noreferrer">
        필터 비교 ↗
      </a>
    </span>
  );
}
