import {useCallback, useEffect, useMemo, useRef, useState, ReactNode} from "react";
import {Link} from "react-router";
import {MappingDetailsLink} from "../../components/mapping/MappingDetailsLink";
import {mappingSetHref} from "../../util/mappingSetUrl";
import {emptyMappingPage, MappingPage, exportMappings, fromJson, buildSearchRequest}
    from "./MappingResultsSlice";
import {useMappingSearch} from "./useMappingVisibility";
import {
    MaterialReactTable,
    type MRT_ColumnDef,
    type MRT_SortingState,
    useMaterialReactTable,
} from 'material-react-table';
import {useUrlPagination, useUrlSorting, useUrlInferenceTypes, useUrlFieldFilters, useUrlExactFilters,
    useUrlWeakPredicates, useUrlIncludeObsolete, fieldFiltersEqual, buildColumnFilters} from "../../util/tableUrlState";
import {Mapping} from "../../model/Mapping.ts";
import {mappingJustificationShortName, mappingJustificationLabel} from "../../model/MappingJustification";
import {InferenceType, DEFAULT_INFERENCE_TYPES, INFERENCE_TYPE_ORDER, asInferenceType} from "../../model/InferenceType";
import {LabelMatchMode, DEFAULT_LABEL_MATCH} from "../../model/LabelMatchMode";
import {CorpusMode, DEFAULT_CORPUS, corpusToRequest} from "../../model/MappingSetCategory";
import {InferenceTypeBadge} from "../../components/mapping/InferenceTypeBadge";
import {InferenceTypeFilterPopover} from "../../components/mapping/InferenceTypeFilterPopover";
import {Alert, IconButton, Tooltip} from "@mui/material";
import {HttpError} from "../../app/api";
import {EyeIcon, ArrowDownTrayIcon} from "@heroicons/react/24/solid";
import {EntityRefCell, CopyButton} from "../../components/mapping/EntityRefCell";
import {ColumnFilterPopover, type FilterFieldDef} from "../../components/mapping/ColumnFilterPopover";
import {ColumnSortPopover, type SortFieldDef} from "../../components/mapping/ColumnSortPopover";
import {ColumnHeaderLabel} from "../../components/mapping/ColumnHelp";
import {SortingContext} from "../../components/mapping/sortingContext";
import {AssertedMappingReportDialog} from "../../components/mapping/AssertedMappingReportDialog";
import {CompareTermsButton} from "../../components/mapping/CompareTermsButton";

// Per-column filter inputs. Each `field` is a canonical Solr field name resolved by
// the backend MappingEnum; the values feed the columnFilters list (AND-combined).
//
// `suggest: "contextual"` gives a column a typeahead faceted over the LIVE search (ADR-0034), so it
// only ever offers values present in the rows on screen, each with the count it would leave. The
// SUBJECT column deliberately has none: a normal search is already subject-side (ADR-0030), so every
// row's subject is something the user just searched for — there is nothing to narrow.
const SUBJECT_FILTER_FIELDS: FilterFieldDef[] = [
    {field: "subject_id", label: "Subject ID"},
    {field: "subject_label", label: "Subject label"},
    {field: "subject_iri", label: "Subject IRI"},
];
const PREDICATE_FILTER_FIELDS: FilterFieldDef[] = [
    {field: "predicate_id", label: "Predicate ID", suggest: "contextual"},
    {field: "predicate_label", label: "Predicate label", suggest: "contextual"},
    {field: "predicate_iri", label: "Predicate IRI", suggest: "contextual"},
];
const OBJECT_FILTER_FIELDS: FilterFieldDef[] = [
    {field: "object_id", label: "Object ID", suggest: "contextual"},
    {field: "object_label", label: "Object label", suggest: "contextual"},
    {field: "object_iri", label: "Object IRI", suggest: "contextual"},
];
// Mapping justification is a closed SEMAPV vocabulary shown by its short CamelCase name (full
// rdfs:label on hover), so it uses a pick-only combobox (`vocab`) rather than a contains box: a typed
// label fragment could never match the raw CURIE the backend filters on. Like the contextual columns
// it is scoped to the live search, so the dropdown only offers justifications present in the current
// results. Picking applies the exact CURIE.
const JUSTIFICATION_FILTER_FIELDS: FilterFieldDef[] = [
    {field: "mapping_justification", label: "Mapping justification", suggest: "vocab",
        formatOption: mappingJustificationShortName, formatOptionTitle: mappingJustificationLabel},
];

// Per-column sort choices (id / label / iri). Same canonical Solr field names as the
// filters; label fields are routed to their `_str` docValue twin by the backend.
const SUBJECT_SORT_FIELDS: SortFieldDef[] = [
    {field: "subject_id", label: "ID"},
    {field: "subject_label", label: "Label"},
    {field: "subject_iri", label: "IRI"},
];
const PREDICATE_SORT_FIELDS: SortFieldDef[] = [
    {field: "predicate_id", label: "ID"},
    {field: "predicate_label", label: "Label"},
    {field: "predicate_iri", label: "IRI"},
];
const OBJECT_SORT_FIELDS: SortFieldDef[] = [
    {field: "object_id", label: "ID"},
    {field: "object_label", label: "Label"},
    {field: "object_iri", label: "IRI"},
];

// Set helpers for the exact-filter set (ADR-0034). New Sets, not mutations: the set is React state
// held in the URL, and mutating it in place would not re-render.
function withField(fields: Set<string>, field: string): Set<string> {
    const next = new Set(fields);
    next.add(field);
    return next;
}

function withoutField(fields: Set<string>, field: string): Set<string> {
    if (!fields.has(field)) {
        return fields;
    }
    const next = new Set(fields);
    next.delete(field);
    return next;
}

// Default sort for the compact table: none, i.e. relevance — the provenance-led ranking (ADR-0027).
// This is deliberately empty rather than a field: an explicit Solr sort *replaces* `score`, so the
// previous `subject_label asc` default silently discarded the ranking and ordered alphabetically.
// The backend names `score desc` when no sort is sent. Module-level so its reference is stable across
// renders (useUrlSorting memoises against it).
const DEFAULT_SORTING: MRT_SortingState = [];

// Flatten the custom filter/sort wrappers and MRT's built-in actions into one row.
// Reserve two text lines so every column's controls share the same row below its heading.
const compactSearchHeaderStyles = {
    '& .Mui-TableHeadCell-Content': {
        flexDirection: 'row',
        flexWrap: 'wrap',
        alignItems: 'center',
        justifyContent: 'start',
    },
    '& .Mui-TableHeadCell-Content-Labels, & .Mui-TableHeadCell-Content-Wrapper, & .Mui-TableHeadCell-Content-Actions': {
        display: 'contents',
        whiteSpace: 'normal',
    },
    '& .Mui-TableHeadCell-Content-Wrapper > span:not(.cursor-help)': {display: 'contents'},
    '& .Mui-TableHeadCell-Content .cursor-help': {
        flexBasis: '100%',
        minHeight: '3rem',
        alignSelf: 'start',
        minWidth: 0,
    },
    '& .Mui-TableHeadCell-Content .MuiIconButton-root': {
        minWidth: 28,
        width: 'auto',
        height: 28,
        p: 0,
        m: 0,
    },
};

// Same-SPO grouping helpers (ADR-0013). A grouped representative carries all its members (including
// itself) in groupMembers; an ungrouped row falls back to the single mapping.
function groupMembersOf(mapping: Mapping): Mapping[] {
    return mapping.groupMembers && mapping.groupMembers.length > 0 ? mapping.groupMembers : [mapping];
}

// Whether a row stands for more than one mapping — the only case where expanding reveals anything
// the collapsed row does not already show. A singleton group still carries group_members (total 1),
// and an ungrouped view (set-detail) carries none at all, so both land on 1 here.
function isMultiMapping(mapping: Mapping): boolean {
    return (mapping.groupSize ?? 1) > 1;
}

// Distinct inference types present in the group, in display order — for the stacked Type badges.
function groupInferenceTypes(mapping: Mapping): InferenceType[] {
    const members = groupMembersOf(mapping);
    return INFERENCE_TYPE_ORDER.filter(type => members.some(member => asInferenceType(member.inferenceType) === type));
}

// The shared value of a per-mapping field across the group, or null when members differ ("Multiple").
function sharedValue(mapping: Mapping, pick: (member: Mapping) => string | undefined): string | null {
    const members = groupMembersOf(mapping);
    const distinct = new Set(members.map(member => (pick(member) || '').trim()));
    return distinct.size <= 1 ? (pick(mapping) || '') : null;
}

/**
 * The results table: a compact, readable table of Subject / Predicate /
 * Object (each an id › label › IRI cell) plus mapping justification, provider, and
 * set. Same-SPO mappings are collapsed into one expandable row (ADR-0013): the parent shows the
 * representative triple with the distinct inference types and a member count, and the row expands to
 * the underlying mappings. Field-level filtering is offered via per-column popovers.
 */
export function NormalResultsTable({ queries, mappingSetIds, subjectPrefixes = [], objectPrefixes = [],
    initialInferenceTypes = DEFAULT_INFERENCE_TYPES, labelMatch = DEFAULT_LABEL_MATCH,
    corpus = DEFAULT_CORPUS, groupBySpo = true, variant = "search", emptyResults }:
    { queries: string[]; mappingSetIds: string[]; subjectPrefixes?: string[]; objectPrefixes?: string[];
      initialInferenceTypes?: InferenceType[]; labelMatch?: LabelMatchMode; corpus?: CorpusMode;
      // Collapse same-SPO mappings into one expandable row (ADR-0013/0023). Default on for a normal
      // search; a set-detail view passes false — scoped to one set the collapse merges almost
      // nothing yet runs an unbounded CollapsingQParser allocation that OOMs Solr on large sets.
      groupBySpo?: boolean;
      emptyResults?: ReactNode;
      // Which column set to render. "search" is the default full set. "set-detail" is the
      // single-set page omits Distance, Type and Mapping set. Mapping confidence is shown in both
      // views. (Mapping provider is hidden by default in
      // both views — see initialState — but stays revealable via the columns menu.)
      variant?: "search" | "set-detail" }) {
    const isSetDetail = variant === "set-detail";
    const [isExporting, setIsExporting] = useState(false);
    const [exportError, setExportError] = useState<string | null>(null);
    const [reportMappingId, setReportMappingId] = useState<string | null>(null);

    // View state (page, size, sort, inference-type filter, field filters) is held in the
    // URL so returning from a mapping's detail page restores exactly what the user was
    // looking at, rather than resetting to the first page with default sort and filters.
    // Changing the sort or a filter resets to the first page (as before) — the URL hooks
    // fold that reset into the same write.
    const [pagination, setPagination] = useUrlPagination();
    const [sorting, setSorting] = useUrlSorting(DEFAULT_SORTING);
    const [inferenceTypes, setInferenceTypes] = useUrlInferenceTypes(initialInferenceTypes, true);
    const [urlFilters, setUrlFilters] = useUrlFieldFilters();
    // The normally-hidden predicates to also show (ADR-0035), read from the `wp` URL param that the
    // search form writes on submit. The table honours it when scoping the query but no longer carries
    // its own control — the "Also show" checkboxes live solely on the search form now.
    const [weakPredicates] = useUrlWeakPredicates(true);
    // Show obsolete terms (ADR-0041), written by the search form's switch as `obs`. Honoured here the
    // same way as the weak predicates: it scopes the query, and there is no separate control on the table.
    const [includeObsolete] = useUrlIncludeObsolete(true);

    // The filter inputs keep their own local state for responsive typing (seeded once from
    // the URL so a restored filter shows in the inputs); a short debounce copies them to
    // the URL, which is the applied layer that drives the backend query. The debounced
    // write only fires when the inputs actually differ from what the URL already holds, so
    // mounting with a restored filter neither refetches nor clobbers the restored page.
    const [fieldFilters, setFieldFilters] = useState<Record<string, string>>(() => urlFilters);
    const initialFieldFilters = useRef(urlFilters).current;

    // Which fields were PICKED from a suggestion rather than typed (ADR-0034). A picked value came
    // out of the index and is unambiguous, so it filters EXACTly; a typed fragment stays "contains".
    const [exactFilters, setExactFilters] = useUrlExactFilters();

    const handleFilterChange = useCallback((field: string, value: string) => {
        setFieldFilters((previous) => ({ ...previous, [field]: value }));
        // Typing over a picked value makes it a fragment again, so it must go back to "contains" —
        // otherwise the box would keep matching exactly while the user edits it, and match nothing.
        setExactFilters(withoutField(exactFilters, field));
    }, [exactFilters, setExactFilters]);

    const handleFilterPick = useCallback((field: string, value: string) => {
        setFieldFilters((previous) => ({ ...previous, [field]: value }));
        setExactFilters(withField(exactFilters, field));
    }, [exactFilters, setExactFilters]);

    useEffect(() => {
        if (fieldFiltersEqual(fieldFilters, urlFilters)) {
            return;
        }
        const timer = setTimeout(() => setUrlFilters(fieldFilters), 400);
        return () => clearTimeout(timer);
    }, [fieldFilters, urlFilters, setUrlFilters]);

    const exactFiltersKey = [...exactFilters].sort().join(",");
    const columnFiltersForBackend = useMemo(
        () => buildColumnFilters(urlFilters, exactFilters),
        [urlFilters, exactFiltersKey]
    );

    const mappingSetIdsKey = mappingSetIds.join(",");
    const subjectPrefixesKey = subjectPrefixes.join(",");
    const objectPrefixesKey = objectPrefixes.join(",");
    // Which asserted corpora to search (ADR-0027); undefined for "both", which sends no filter.
    const mappingSetCategory = useMemo(() => corpusToRequest(corpus), [corpus]);

    // The live search, for the column filters' contextual suggestions (ADR-0034). Built with the SAME
    // buildSearchRequest that fetchMappings uses, so the values offered are faceted over exactly the
    // rows on screen and can never yield zero. Memoised on the same primitive keys as the useQuery
    // key below — without that, a fresh object every render would re-memoise the column definitions
    // on every render, which is the thing ColumnFilterPopover's local input state exists to avoid.
    const weakPredicatesKey = weakPredicates.join(",");
    const suggestContext = useMemo(
        () => buildSearchRequest(
            queries, pagination.pageIndex, pagination.pageSize, columnFiltersForBackend, sorting,
            mappingSetIds, inferenceTypes, false,
            subjectPrefixes, objectPrefixes, labelMatch, mappingSetCategory, weakPredicates,
            includeObsolete),
        [queries, pagination.pageIndex, pagination.pageSize, columnFiltersForBackend, sorting,
            mappingSetIdsKey, inferenceTypes.join(","), subjectPrefixesKey, objectPrefixesKey,
            labelMatch, mappingSetCategory, weakPredicatesKey, includeObsolete]
    );
    const { data, isLoading, isError } = useMappingSearch({
        ...suggestContext,
        ...(groupBySpo ? {groupBySpo} : {}),
    });

    // Cross-ontology export (ADR-0024): download the full result as SSSOM-compliant TSV.
    const handleExport = useCallback(() => {
        setExportError(null);
        setIsExporting(true);
        exportMappings(queries, columnFiltersForBackend, mappingSetIds, inferenceTypes,
            subjectPrefixes, objectPrefixes, labelMatch, mappingSetCategory, weakPredicates,
            includeObsolete)
            .catch((error: unknown) => setExportError(error instanceof HttpError
                ? `Download failed (HTTP ${error.status}). Please try again. If the problem persists, try fewer mappings.`
                : 'Download failed. Check your connection and try again. If the problem persists, try fewer mappings.'))
            .finally(() => setIsExporting(false));
    }, [queries, columnFiltersForBackend, mappingSetIds, inferenceTypes,
        subjectPrefixes, objectPrefixes, labelMatch, mappingSetCategory, weakPredicates, includeObsolete]);

    const mappingResults: MappingPage = data ? fromJson(data) : emptyMappingPage;

    const columns = useMemo<MRT_ColumnDef<Mapping>[]>(
        () => [
            {
                id: "subject_label",
                accessorFn: (row) => row.subjectLabel,
                header: "Subject",
                size: isSetDetail ? 320 : 190,
                Header: () => (
                    <span className="flex items-center gap-1">
                        <ColumnHeaderLabel topic="subject_label" label="Subject" />
                        <ColumnFilterPopover title="Subject" fields={SUBJECT_FILTER_FIELDS} onChange={handleFilterChange} initialValues={initialFieldFilters} />
                        <ColumnSortPopover title="Subject" fields={SUBJECT_SORT_FIELDS} onApply={setSorting} />
                    </span>
                ),
                Cell: ({ row }) => (
                    <EntityRefCell
                        id={row.original.subjectId}
                        iri={row.original.subjectIri}
                        label={row.original.subjectLabel}
                        showOlsLink
                    />
                ),
            },
            {
                id: "predicate_label",
                accessorFn: (row) => row.predicateLabel,
                header: "Predicate",
                size: isSetDetail ? 240 : 145,
                Header: () => (
                    <span className="flex items-center gap-1">
                        <ColumnHeaderLabel topic="predicate_label" label="Predicate" />
                        <ColumnFilterPopover title="Predicate" fields={PREDICATE_FILTER_FIELDS} onChange={handleFilterChange} onPick={handleFilterPick} suggestContext={suggestContext} initialValues={initialFieldFilters} />
                        <ColumnSortPopover title="Predicate" fields={PREDICATE_SORT_FIELDS} onApply={setSorting} />
                    </span>
                ),
                Cell: ({ row }) => (
                    <EntityRefCell
                        id={row.original.predicateId}
                        iri={row.original.predicateIri}
                        label={row.original.predicateLabel}
                        modifier={row.original.predicateModifier}
                    />
                ),
            },
            {
                id: "object_label",
                accessorFn: (row) => row.objectLabel,
                header: "Object",
                size: isSetDetail ? 320 : 190,
                Header: () => (
                    <span className="flex items-center gap-1">
                        <ColumnHeaderLabel topic="object_label" label="Object" />
                        <ColumnFilterPopover title="Object" fields={OBJECT_FILTER_FIELDS} onChange={handleFilterChange} onPick={handleFilterPick} suggestContext={suggestContext} initialValues={initialFieldFilters} />
                        <ColumnSortPopover title="Object" fields={OBJECT_SORT_FIELDS} onApply={setSorting} />
                    </span>
                ),
                Cell: ({ row }) => (
                    <EntityRefCell
                        id={row.original.objectId}
                        iri={row.original.objectIri}
                        label={row.original.objectLabel}
                        showOlsLink
                    />
                ),
            },
            {
                id: "mapping_justification",
                accessorFn: (row) => row.mappingJustification,
                header: "Mapping justification",
                enableSorting: false,
                size: isSetDetail ? 200 : 135,
                Header: () => (
                    <span className="flex items-center gap-1">
                        <ColumnHeaderLabel topic="mapping_justification" label="Mapping justification" />
                        <ColumnFilterPopover
                            title="Mapping justification"
                            fields={JUSTIFICATION_FILTER_FIELDS}
                            onChange={handleFilterChange}
                            onPick={handleFilterPick}
                            suggestContext={suggestContext}
                            initialValues={initialFieldFilters}
                        />
                    </span>
                ),
                Cell: ({ row }) => {
                    const shared = sharedValue(row.original, (member) => member.mappingJustification);
                    return shared === null
                        ? <span className="italic text-gray-500">Multiple</span>
                        : <span className="break-all" title={mappingJustificationLabel(shared)}>{mappingJustificationShortName(shared)}</span>;
                },
            },
            // Mapping confidence, shown in every view. A same-SPO group (search view) can span sets
            // with different confidences, so it shares the Justification/Provider "Multiple" handling;
            // the set-detail view is ungrouped, so it collapses to the single mapping's value. No
            // value (many mappings carry no confidence) renders as an em dash, not a fabricated number.
            {
                id: "confidence",
                accessorFn: (row) => row.confidence,
                header: "Mapping confidence",
                enableSorting: false,
                size: isSetDetail ? 240 : 105,
                Header: () => <ColumnHeaderLabel topic="confidence" label="Mapping confidence" />,
                Cell: ({ row }) => {
                    const shared = sharedValue(row.original, (member) =>
                        typeof member.confidence === "number" ? String(member.confidence) : "");
                    return (
                        <div className="flex flex-col items-start gap-3">
                            {shared === null
                                ? <span className="italic text-gray-500">Multiple</span>
                                : shared === ""
                                    ? <span className="text-gray-400">—</span>
                                    : <span>{shared}</span>}
                            {isSetDetail && row.original.inferenceType === 'ASSERTED' && (
                                <button type="button"
                                    className="whitespace-nowrap rounded-md border border-link-default bg-link-default px-3 py-2 text-left text-sm font-semibold text-white transition-shadow hover:shadow-md focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-link-default disabled:cursor-not-allowed disabled:opacity-50"
                                    disabled={!row.original.mappingId}
                                    title={row.original.mappingId ? undefined : 'Full details are unavailable for this mapping.'}
                                    aria-haspopup="dialog"
                                    onClick={() => setReportMappingId(row.original.mappingId || null)}>
                                    Report incorrect mapping
                                </button>
                            )}
                        </div>
                    );
                },
            },
            // Distance: hops behind the mapping — 1 for asserted, the chain length for an inference.
            // A same-SPO group can mix an asserted row with inferences of other lengths, so it shares
            // the confidence column's "Multiple" handling. The filter is a dropdown of MAXIMA ("at
            // most N hops"): 1..min(realMax, 5), where realMax is the largest hop count present in the
            // current search (faceted over the live search, ADR-0034). Capped at 5: a long inference
            // tail (the corpus reaches distance 12) would otherwise stretch the list to a dozen
            // barely-used hop counts. "All" (no filter) is added only when that cap bites — realMax > 5,
            // so "at most 5" would hide the longer rows; below the cap the top number already selects
            // everything and doubles as the default. The backend turns the picked value into a
            // distance:[* TO N] range, applied before grouping, so a group keeps only its members
            // within N hops. Omitted on the mapping set page.
            ...(isSetDetail ? [] : [{
                id: "distance",
                accessorFn: (row: Mapping) => row.distance,
                header: "Distance",
                enableSorting: false,
                size: 100,
                Header: () => (
                    <span className="flex items-center gap-1">
                        <ColumnHeaderLabel topic="distance" label="Distance" />
                        <ColumnFilterPopover
                            title="Distance"
                            fields={[{ field: "distance", label: "Max distance", suggest: "range", rangeMax: 5 }]}
                            onChange={handleFilterChange}
                            suggestContext={suggestContext}
                            initialValues={initialFieldFilters}
                        />
                    </span>
                ),
                Cell: ({ row }: { row: { original: Mapping } }) => {
                    const shared = sharedValue(row.original, (member) =>
                        typeof member.distance === "number" ? String(member.distance) : "");
                    if (shared === null) {
                        return <span className="italic text-gray-500">Multiple</span>;
                    }
                    return shared === ""
                        ? <span className="text-gray-400">—</span>
                        : <span>{shared}</span>;
                },
            } as MRT_ColumnDef<Mapping>]),
            // Type: dropped on a set-detail page (a single set has a single inference type).
            ...(isSetDetail ? [] : [{
                id: "inference_type",
                accessorFn: (row: Mapping) => row.inferenceType,
                header: "Type",
                enableSorting: false,
                size: 110,
                Header: () => (
                    <span className="flex items-center gap-1">
                        <ColumnHeaderLabel topic="inference_type" label="Type" />
                        <InferenceTypeFilterPopover value={inferenceTypes} onChange={setInferenceTypes} />
                    </span>
                ),
                Cell: ({ row }: { row: { original: Mapping } }) => (
                    <div className="flex flex-col gap-0.5">
                        <div className="flex flex-wrap gap-1">
                            {groupInferenceTypes(row.original).map((type) => (
                                <InferenceTypeBadge key={type} value={type} />
                            ))}
                        </div>
                        {isMultiMapping(row.original) && (
                            <MappingDetailsLink className="text-xs text-link-default hover:underline"
                                title="View all supporting records across the dataset"
                                to={`/mapping/${encodeURIComponent(row.original.mappingId)}#supporting-mappings`}>
                                {row.original.groupSize} matching records · View all support
                            </MappingDetailsLink>
                        )}
                    </div>
                ),
            } as MRT_ColumnDef<Mapping>]),
            {
                id: "mapping_provider",
                accessorFn: (row) => row.mappingProvider,
                header: "Mapping provider",
                enableSorting: false,
                size: 170,
                Header: () => (
                    <span className="flex items-center gap-1">
                        <ColumnHeaderLabel topic="mapping_provider" label="Mapping provider" />
                        <ColumnFilterPopover
                            title="Mapping provider"
                            fields={[{ field: "mapping_provider", label: "Mapping provider" }]}
                            onChange={handleFilterChange}
                            initialValues={initialFieldFilters}
                        />
                    </span>
                ),
                Cell: ({ row }) => {
                    const shared = sharedValue(row.original, (member) => member.mappingProvider);
                    return shared === null
                        ? <span className="italic text-gray-500">Multiple</span>
                        : <span className="break-all">{shared}</span>;
                },
            },
            // Mapping set: dropped on a set-detail page (every row belongs to the same set).
            ...(isSetDetail ? [] : [{
                id: "mapping_set",
                accessorFn: (row: Mapping) => row.mappingSetTitle || row.mappingSetId,
                header: "Mapping set",
                enableSorting: false,
                size: 150,
                Header: () => <ColumnHeaderLabel topic="mapping_set" label="Mapping set" />,
                Cell: ({ row }: { row: { original: Mapping } }) => {
                    // One row can span several sets; show "Multiple sets" rather than a misleading single set.
                    if (sharedValue(row.original, (member) => member.mappingSetId) === null) {
                        return <span className="italic text-gray-500">Multiple sets</span>;
                    }
                    const setId = row.original.mappingSetId;
                    const title = row.original.mappingSetTitle;
                    if (!setId) {
                        return <span className="font-semibold break-words">{title || "—"}</span>;
                    }
                    // The set links to its detail page (/mapping-set). When there is a title, it is
                    // the link and the id sits below as muted text; with no title the id itself is the
                    // link. The copy button is always available and never navigates (it is a sibling
                    // of the link, not nested in it).
                    return (
                        <div className="flex flex-col gap-0.5 min-w-0">
                            {title && (
                                <Link to={mappingSetHref(setId)} className="font-semibold break-words text-link-default hover:underline"
                                      title="View mapping set details">
                                    {title}
                                </Link>
                            )}
                            <div className="flex items-start text-xs text-gray-500">
                                {title
                                    ? <span className="break-all">{setId}</span>
                                    : <Link to={mappingSetHref(setId)} className="break-all text-link-default hover:underline"
                                            title="View mapping set details">{setId}</Link>}
                                <CopyButton value={setId} title="Copy mapping set id" />
                            </div>
                        </div>
                    );
                },
            } as MRT_ColumnDef<Mapping>]),
        ],
        [handleFilterChange, setSorting, inferenceTypes, setInferenceTypes, initialFieldFilters,
            isSetDetail]
    );

    const table = useMaterialReactTable({
        columns,
        data: mappingResults.mappings,
        // Mapping provider is hidden by default in every view (often empty, or the same for every row);
        // enableHiding keeps it revealable via the columns button. Uncontrolled, so the user's toggle
        // sticks.
        initialState: { columnVisibility: { mapping_provider: false } },
        enableColumnOrdering: true,
        enableColumnFilters: false, // field filtering is driven by the per-column popovers
        enableSorting: false, // sorting is driven by the per-column sort popovers
        enableGlobalFilter: false,
        enableFullScreenToggle: false,
        enableDensityToggle: false,
        manualPagination: true,
        manualSorting: true,
        // Same-SPO grouping (ADR-0013): only rows backing more than one mapping can expand; the detail
        // panel lists the underlying members.
        enableExpanding: true,
        getRowCanExpand: (row) => isMultiMapping(row.original),
        // MRT decides the expand button's state from whether renderDetailPanel RETURNS something, not
        // from getRowCanExpand (MRT_ExpandButton: `disabled={!canExpand && !detailPanel}`). A panel
        // that always returned markup therefore put a live chevron on every row, including
        // single-mapping ones where opening it only restated the row. Returning undefined for those
        // makes the two agree.
        renderDetailPanel: ({ row }) => {
            if (!isMultiMapping(row.original)) {
                return undefined;
            }
            const members = groupMembersOf(row.original);
            const total = row.original.groupSize ?? members.length;
            const overflow = total - members.length;
            return (
                <div className="px-4 py-2">
                    <div className="text-sm font-medium mb-2">{total} records matching your search for this mapping</div>
                    <table className="w-full text-sm">
                        <thead>
                            <tr className="text-left text-gray-500">
                                <th className="py-1 pr-4 font-medium">
                                    <ColumnHeaderLabel topic="inference_type" label="Type" />
                                </th>
                                <th className="py-1 pr-4 font-medium">
                                    <ColumnHeaderLabel topic="mapping_justification" label="Mapping justification" />
                                </th>
                                <th className="py-1 pr-4 font-medium">
                                    <ColumnHeaderLabel topic="confidence" label="Mapping confidence" />
                                </th>
                                <th className="py-1 pr-4 font-medium">
                                    <ColumnHeaderLabel topic="distance" label="Distance" />
                                </th>
                                <th className="py-1 pr-4 font-medium">
                                    <ColumnHeaderLabel topic="mapping_set" label="Mapping set" />
                                </th>
                                <th className="py-1" />
                            </tr>
                        </thead>
                        <tbody>
                            {members.map((member, index) => (
                                <tr key={member.mappingId || index} className="border-t border-gray-200 align-top">
                                    <td className="py-1 pr-4"><InferenceTypeBadge value={member.inferenceType} /></td>
                                    <td className="py-1 pr-4 break-all" title={mappingJustificationLabel(member.mappingJustification)}>
                                        {mappingJustificationShortName(member.mappingJustification)}
                                    </td>
                                    <td className="py-1 pr-4">
                                        {typeof member.confidence === "number"
                                            ? member.confidence
                                            : <span className="text-gray-400">—</span>}
                                    </td>
                                    <td className="py-1 pr-4">
                                        {typeof member.distance === "number"
                                            ? member.distance
                                            : <span className="text-gray-400">—</span>}
                                    </td>
                                    <td className="py-1 pr-4">
                                        {member.mappingSetId ? (
                                            <>
                                                <Link to={mappingSetHref(member.mappingSetId)}
                                                      className="font-semibold break-words text-link-default hover:underline"
                                                      title="View mapping set details">
                                                    {member.mappingSetTitle || member.mappingSetId}
                                                </Link>
                                                {member.mappingSetTitle && (
                                                    <div className="text-xs text-gray-500 break-all">{member.mappingSetId}</div>
                                                )}
                                            </>
                                        ) : (
                                            <div className="font-semibold break-words">{member.mappingSetTitle || "—"}</div>
                                        )}
                                    </td>
                                    <td className="py-1">
                                        <Tooltip title="View mapping details">
                                            <IconButton
                                                size="small"
                                                component={MappingDetailsLink}
                                                to={`/mapping/${encodeURIComponent(member.mappingId)}`}
                                                state={{mapping: member}}
                                            >
                                                <EyeIcon className="h-4 w-4" />
                                            </IconButton>
                                        </Tooltip>
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                    {overflow > 0 && (
                        <div className="mt-2 text-sm text-tertiary">
                            {overflow} more matching records.{' '}
                            <MappingDetailsLink className="text-link-default hover:underline"
                                to={`/mapping/${encodeURIComponent(row.original.mappingId)}#supporting-mappings`}>
                                View all supporting mappings
                            </MappingDetailsLink>
                        </div>
                    )}
                </div>
            );
        },
        // A single-mapping row keeps no chevron at all, not a greyed-out one: there is nothing behind
        // it, so a disabled control would only invite the click it refuses. `visibility` rather than
        // `display` so the expand column keeps its width and the Subject column stays aligned down
        // the table.
        muiExpandButtonProps: ({ row }) => ({
            sx: { visibility: isMultiMapping(row.original) ? 'visible' : 'hidden' },
        }),
        // Likewise the header's expand-all control, when no row on the page can expand.
        muiExpandAllButtonProps: ({ table: tableInstance }) => ({
            sx: { visibility: tableInstance.getCanSomeRowsExpand() ? 'visible' : 'hidden' },
        }),
        // Clicking anywhere on a multi-mapping row toggles it, so the target is the whole row rather
        // than just the chevron. Three things must not toggle: the detail panel itself (it receives
        // these same props, and would collapse on any click inside it), a click that landed on a link
        // or button (that control owns it — OLS links, copy buttons, the set link, the details eye),
        // and a click that merely ended a text selection.
        muiTableBodyRowProps: ({ row, isDetailPanel }) => {
            if (isDetailPanel || !isMultiMapping(row.original)) {
                return {};
            }
            return {
                onClick: (event) => {
                    if ((event.target as HTMLElement).closest('a, button, input, [role="button"]')) {
                        return;
                    }
                    if (window.getSelection()?.toString()) {
                        return;
                    }
                    row.toggleExpanded();
                },
                sx: { cursor: 'pointer' },
            };
        },
        enableRowActions: true,
        positionActionsColumn: 'last',
        renderRowActions: ({ row }) => (
            <div className="flex flex-col items-start gap-1">
                <CompareTermsButton mapping={row.original} compact />
                <Tooltip title="View mapping details">
                    <IconButton
                        size="small"
                        component={MappingDetailsLink}
                        to={`/mapping/${encodeURIComponent(row.original.mappingId)}`}
                        state={{mapping: row.original}}
                    >
                        <EyeIcon className="h-5 w-5" />
                    </IconButton>
                </Tooltip>
            </div>
        ),
        displayColumnDefOptions: {
            'mrt-row-expand': {size: isSetDetail ? 60 : 40},
            'mrt-row-actions': {header: '', size: isSetDetail ? 60 : 40},
        },
        // Fixed layout lets long labels wrap instead of widening the whole results table.
        // Below laptop width, scroll within the table rather than squeezing away its controls.
        muiTableProps: {sx: isSetDetail ? {} : {tableLayout: 'fixed', minWidth: 1205}},
        muiTablePaperProps: {
            sx: {
                '& .MuiBox-root:has(.MuiTablePagination-root)': {
                    justifyContent: 'center',
                    width: '100%',
                    display: 'flex'
                }
            },
        },
        renderEmptyRowsFallback: emptyResults ? () => isError
            ? <p className="p-6">Unable to load mappings. Please try again.</p>
            : mappingResults.totalElements === 0 ? emptyResults
                : <div className="p-6 text-left whitespace-normal">
                    <p>No mappings on this page.</p>
                    <button type="button" className="link-default" onClick={() =>
                        setPagination(previous => ({...previous, pageIndex: 0}))}>Go to the first page</button>
                </div> : undefined,
        muiTableBodyProps: {
            children: isLoading ? (
                <tr style={{ height: '200px' }}>
                    <td />
                </tr>
            ) : undefined,
            sx: {
                //stripe the rows, make odd rows a darker color
                '& tr:nth-of-type(even) > td': {
                    backgroundColor: '#F3F4F6',
                },
            },
        },
        muiTableBodyCellProps: {
            sx: {
                verticalAlign: 'top',
                ...(!isSetDetail ? {px: 1, overflowWrap: 'anywhere'} : {}),
            },
        },
        muiTableHeadCellProps: {
            sx: {
                fontWeight: 'bold',
                fontSize: '16px',
                ...(!isSetDetail ? {px: 1, ...compactSearchHeaderStyles} : {}),
            },
        },
        muiToolbarAlertBannerProps: isError
            ? {
                color: 'error',
                children: 'Error loading data',
            }
            : undefined,
        paginationDisplayMode: 'pages',
        muiPaginationProps: {
            rowsPerPageOptions: [5, 10, 20, 30, 50],
            boundaryCount: 1,
            color: 'primary',
            size: 'medium',
            siblingCount: 1,
        },
        onPaginationChange: setPagination,
        rowCount: (mappingResults?.totalElements) ?? 0,
        state: {
            isLoading,
            pagination,
            showAlertBanner: isError,
            sorting
        },
        enableHiding: true,
        enableTopToolbar: true,
        renderTopToolbarCustomActions: () => (
            <div className="flex flex-wrap items-center gap-3">
                {!isLoading && !isError && (
                    <span className="text-sm text-tertiary">
                        {/* totalElements is the collapsed spo_key group count when grouping is on
                            (ADR-0023) and the raw mapping count when it is off (set-detail); the
                            "Mappings found" wording keeps the label jargon-free across both modes. */}
                        Mappings found: {(mappingResults?.totalElements ?? 0).toLocaleString()}
                        {subjectPrefixes.length > 0 ? ` · from ${subjectPrefixes.join(", ")}` : ""}
                        {objectPrefixes.length > 0 ? ` → ${objectPrefixes.join(", ")}` : ""}
                    </span>
                )}
                {/* No preset order control: results default to the backend's Strongest-evidence
                    ranking (empty sort → score desc, ADR-0027). Per-column "Sort by" popovers on the
                    Subject/Predicate/Object headers remain the way to reorder; clearing them returns
                    to Strongest evidence. */}
                <Tooltip title="Download all results as SSSOM-compliant TSV">
                    <span>
                        <button type="button" onClick={handleExport} disabled={isExporting}
                                aria-busy={isExporting}
                                className="button-secondary flex items-center gap-2 px-3 py-1 disabled:opacity-50">
                            <ArrowDownTrayIcon className="w-5 h-5" aria-hidden="true" />
                            {isExporting ? 'Preparing download…' : 'Download TSV'}
                        </button>
                    </span>
                </Tooltip>
            </div>
        ),
    });

    return (
        <>
            {exportError && (
                <Alert severity="error" onClose={() => setExportError(null)} sx={{mb: 2}}>
                    {exportError}
                </Alert>
            )}
            {isLoading && (
                <div className="flex justify-center p-8">
                    <div className="spinner-default w-10 h-10 animate-spin" role="status">
                        <span className="sr-only">Loading...</span>
                    </div>
                </div>
            )}
            <SortingContext.Provider value={sorting}>
                <MaterialReactTable table={table} />
            </SortingContext.Provider>
            <AssertedMappingReportDialog mappingId={reportMappingId}
                onClose={() => setReportMappingId(null)} />
        </>
    );
}
