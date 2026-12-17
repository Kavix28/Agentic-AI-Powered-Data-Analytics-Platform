const BUNDLED_SAMPLE_CSVS = [
  { filename: "sales.csv", path: "/sample-data/sales.csv" },
  { filename: "customers.csv", path: "/sample-data/customers.csv" },
  { filename: "products.csv", path: "/sample-data/products.csv" },
] as const;

export async function fetchBundledSampleFiles(): Promise<File[]> {
  const loaded: File[] = [];
  for (const item of BUNDLED_SAMPLE_CSVS) {
    const resp = await fetch(item.path);
    if (!resp.ok) {
      throw new Error(`Unable to load bundled sample file '${item.filename}' (HTTP ${resp.status}).`);
    }
    const blob = await resp.blob();
    loaded.push(new File([blob], item.filename, { type: "text/csv" }));
  }
  return loaded;
}
