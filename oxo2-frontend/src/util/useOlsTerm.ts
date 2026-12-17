import { useQuery } from '@tanstack/react-query';
import { fetchOlsTermUrl } from './olsUrl';

/** Share exact-term resolution and its cache between OLS links and the comparison panes. */
export function useOlsTerm(id?: string, iri?: string) {
    return useQuery({
        queryKey: ['olsTerm', id, iri],
        queryFn: ({signal}) => fetchOlsTermUrl(id, iri, signal),
        enabled: !!(id || iri),
        staleTime: 24 * 60 * 60_000,
        gcTime: 30 * 60_000,
        retry: false,
        refetchOnWindowFocus: false,
    });
}
