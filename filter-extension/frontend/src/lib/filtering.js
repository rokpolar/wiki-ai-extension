/** Match RAM constraints in one SKU; aggregate lists never imply a cross product. */
const activeTags = (filters) => Object.entries(filters).filter(([, values]) => Array.isArray(values) && values.length);
const activeRanges = (filters) => Object.entries(filters).filter(([, range]) => range && (range.min != null || range.max != null));

function matchesAttributes(item, tags, ranges) {
  for (const [field, values] of tags) {
    if (!values.some((value) => (item.tags?.[field] || []).includes(String(value)))) return false;
  }
  for (const [field, range] of ranges) {
    const values = item.values?.[field] ?? (item.num?.[field] != null ? [item.num[field]] : []);
    const selected = tags.find(([tagField]) => tagField === field)?.[1];
    if (!values.some((value) => (!selected || selected.includes(String(value))) && (range.min == null || value >= range.min) && (range.max == null || value <= range.max))) return false;
  }
  return true;
}

export function matchesFilters(item, tagFilters = {}, rangeFilters = {}, skuFields = [], configFields = []) {
  const tags = activeTags(tagFilters), ranges = activeRanges(rangeFilters);
  const configSet = new Set(configFields);
  const configTags = tags.filter(([f]) => configSet.has(f)), configRanges = ranges.filter(([f]) => configSet.has(f));
  if (configTags.length || configRanges.length) {
    if (!item.configurations?.some((row) => matchesAttributes(row, configTags, configRanges))) return false;
  }
  const remainingTags = Object.fromEntries(tags.filter(([f]) => !configSet.has(f)));
  const remainingRanges = Object.fromEntries(ranges.filter(([f]) => !configSet.has(f)));
  return matchesSkuFilters(item, remainingTags, remainingRanges, skuFields);
}

function matchesSkuFilters(item, tagFilters, rangeFilters, skuFields) {
  const tags = activeTags(tagFilters), ranges = activeRanges(rangeFilters);
  const fields = new Set(skuFields);
  if (!matchesAttributes(item, tags.filter(([f]) => !fields.has(f)), ranges.filter(([f]) => !fields.has(f)))) return false;
  const skuTags = tags.filter(([f]) => fields.has(f)), skuRanges = ranges.filter(([f]) => fields.has(f));
  const selectedFields = new Set([...skuTags, ...skuRanges].map(([field]) => field));
  if (!selectedFields.size) return true;
  if (item.skus?.length) return item.skus.some((sku) => matchesAttributes(sku, skuTags, skuRanges));
  // Legacy single-spec products remain searchable. Independent multi-value fields
  // can answer one constraint, but do not establish a combined SKU specification.
  if (selectedFields.size > 1 && [...selectedFields].some((field) => (item.values?.[field] || item.tags?.[field] || []).length > 1)) return false;
  return matchesAttributes(item, skuTags, skuRanges);
}

/** Only comparable numeric columns exist in num; each price column fixes currency and basis. */
export function sortItems(items, key, locale = "ko") {
  return [...items].sort((a, b) => {
    if (!key) return a.title.localeCompare(b.title, locale);
    const av = a.num?.[key], bv = b.num?.[key];
    if (!Number.isFinite(av)) return Number.isFinite(bv) ? 1 : a.title.localeCompare(b.title, locale);
    if (!Number.isFinite(bv)) return -1;
    return bv - av || a.title.localeCompare(b.title, locale);
  });
}
