import { useQuery } from "@tanstack/react-query";

import { useApi } from "@/api/context";
import { listingSearchQuery } from "@/api/queries";
import type { Listing } from "@/api/types";
import { useDebounced } from "@/features/screener/use-debounced";

const NONE: Listing[] = [];

/** The server's matches for the words in a search box, asked for once they stand still. */
export function useListingSearch(text: string) {
  const api = useApi();
  // The route takes 100 characters at most. A longer question for the assistant is not a stock.
  const typed = text.trim().slice(0, 100);
  const asked = useDebounced(typed, 150);
  const search = useQuery(listingSearchQuery(api, asked));
  // Only the answer to the words in the box: rows of older words must not take an Enter.
  const current = typed !== "" && asked === typed;
  const data = current ? search.data : undefined;
  const failed = current && search.isError;
  const directory = data?.directory;
  return {
    results: data?.results ?? NONE,
    synthetic: directory?.synthetic ?? false,
    notSynced: directory?.count === 0 && !directory.synthetic,
    waiting: typed !== "" && !data && !failed,
    failed,
    retry: () => void search.refetch(),
  };
}

export function NotSynced() {
  return (
    <span>
      The list of shares is not synced yet. Run <code>python -m harness_api.listings sync</code>.
    </span>
  );
}

/** What to know before a stock is picked. Made-up companies have no real price by design. */
export function ListingNotes({ listing, synthetic }: { listing: Listing; synthetic: boolean }) {
  return (
    <>
      {listing.status === "delisted" && <Note>delisted</Note>}
      {!synthetic && !listing.has_prices && <Note>no price</Note>}
    </>
  );
}

function Note({ children }: { children: string }) {
  return <span className="shrink-0 text-2xs text-muted-foreground">{children}</span>;
}
