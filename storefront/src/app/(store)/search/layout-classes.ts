// Shared by the page and its skeleton, so nothing moves when the results arrive.

export const COLUMNS = "flex items-start gap-8";
export const SIDEBAR = "hidden w-56 shrink-0 lg:block";
export const RESULTS = "flex min-w-0 flex-1 flex-col gap-4";
/** The number of columns must divide RESULTS_PER_PAGE. */
export const RESULT_GRID =
  "grid grid-cols-2 gap-x-4 gap-y-10 md:grid-cols-3 md:gap-x-6 xl:grid-cols-4";
