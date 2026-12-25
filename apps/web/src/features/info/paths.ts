const under = (path: string, place: string) => path === place || path.startsWith(`${place}/`);

/** The terms, the privacy notice and the risk notice. They open without a sign-in. */
export const isPublicPath = (path: string): boolean => under(path, "/legal");
