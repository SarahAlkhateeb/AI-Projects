/** Stands in for @remotion/google-fonts in the web page, whose fonts are inside the file: keeps Google's addresses out of it. */
const never = (): never => { throw new Error("the web page embeds its fonts; __LM_FONTS_EMBEDDED__ is not set"); };
export const loadFont = never;
export const getInfo = never;
