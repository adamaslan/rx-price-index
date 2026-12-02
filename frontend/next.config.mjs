const demo = process.env.NEXT_PUBLIC_DEMO === "1";
const base = process.env.NEXT_PUBLIC_BASE_PATH ?? "";

// The Pages build is a static export under /<repo>; the normal build is unchanged.
export default demo ? { output: "export", basePath: base, images: { unoptimized: true } } : {};
