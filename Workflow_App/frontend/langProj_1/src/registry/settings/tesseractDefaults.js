// src/registry/settings/tesseractDefaults.js
// Shared by node_registration.ts (new-node defaults) and tesseractOcrSettings.jsx.

export const TESSERACT_PRE_DEFAULTS = {
  upscale:   { enabled: false, factor: 2 },
  grayscale: { enabled: true },
  denoise:   { enabled: false, strength: 10 },
  sharpen:   { enabled: false, strength: 0.5 },
  contrast:  { enabled: false, factor: 1.5 },
  clahe:     { enabled: false, clip_limit: 2, tile_size: 8 },
  otsu:      { enabled: false },
  adaptive:  { enabled: false, block_size: 31, constant: 11 },
};

export const TESSERACT_STROKE_DEFAULTS = { enabled: false, min_width: 3, max_width: 8, normalize: false };

export const TESSERACT_SKEW_DEFAULTS = { enabled: false, angle_min: -45, angle_max: 45, angle_step: 1 };

export const TESSERACT_PIXEL_DEFAULTS = {
  enabled: false, show_boxes: true, box_width: 100, box_height: 100,
  stride_x: 50, stride_y: 50, pixel_threshold: 160, density_threshold: 2,
};

export const TESSERACT_DEFAULTS = {
  config_mode: "static",
  image_asset: null,
  languages: ["eng"],
  psm: 3,
  orientation_mode: "off",
  preprocess: TESSERACT_PRE_DEFAULTS,
  osd_orientation: true,
  skew: TESSERACT_SKEW_DEFAULTS,
  pixel_analysis: TESSERACT_PIXEL_DEFAULTS,
  stroke: TESSERACT_STROKE_DEFAULTS,
  save_processed_image: false,
  timeout_seconds: 120,
};

export const freshTesseractDefaults = () => JSON.parse(JSON.stringify(TESSERACT_DEFAULTS));

export const mergePreprocess = (saved) =>
  Object.fromEntries(
    Object.entries(TESSERACT_PRE_DEFAULTS).map(([k, d]) => [k, { ...d, ...((saved && saved[k]) || {}) }])
  );

export const mergeStroke = (saved) => ({ ...TESSERACT_STROKE_DEFAULTS, ...(saved || {}) });

export const mergeSkew = (saved) => ({ ...TESSERACT_SKEW_DEFAULTS, ...(saved || {}) });
export const mergePixel = (saved) => ({ ...TESSERACT_PIXEL_DEFAULTS, ...(saved || {}) });