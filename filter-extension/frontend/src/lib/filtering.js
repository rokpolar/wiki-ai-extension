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

export function matchesFilters(item, tagFilters = {}, rangeFilters = {}, skuFields = [], configurationFields = []) {
  const tags = activeTags(tagFilters), ranges = activeRanges(rangeFilters);
  const configurationSet = new Set(configurationFields);
  const configurationTags = tags.filter(([field]) => configurationSet.has(field));
  const configurationRanges = ranges.filter(([field]) => configurationSet.has(field));
  if (configurationTags.length || configurationRanges.length) {
    const rows = item.configurations?.length ? item.configurations : [item];
    if (!rows.some((row) => matchesAttributes(row, configurationTags, configurationRanges))) return false;
  }
  const fields = new Set([...skuFields, ...configurationFields]);
  if (!matchesAttributes(item, tags.filter(([f]) => !fields.has(f)), ranges.filter(([f]) => !fields.has(f)))) return false;
  const skuSet = new Set(skuFields);
  const skuTags = tags.filter(([f]) => skuSet.has(f)), skuRanges = ranges.filter(([f]) => skuSet.has(f));
  const selectedFields = new Set([...skuTags, ...skuRanges].map(([field]) => field));
  if (!selectedFields.size) return true;
  if (item.skus?.length) return item.skus.some((sku) => matchesAttributes(sku, skuTags, skuRanges));
  // Legacy single-spec products remain searchable. Independent multi-value fields
  // can answer one constraint, but do not establish a combined SKU specification.
  if (selectedFields.size > 1 && [...selectedFields].some((field) => (item.values?.[field] || item.tags?.[field] || []).length > 1)) return false;
  return matchesAttributes(item, skuTags, skuRanges);
}
