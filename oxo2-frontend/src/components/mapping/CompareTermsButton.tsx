import { useId, useState, type MouseEvent } from 'react';
import Dialog from '@mui/material/Dialog';
import IconButton from '@mui/material/IconButton';
import Tooltip from '@mui/material/Tooltip';
import { ArrowsRightLeftIcon, XMarkIcon } from '@heroicons/react/24/outline';
import { Mapping } from '../../model/Mapping';
import { useOlsTerm } from '../../util/useOlsTerm';

function OlsTermPane({ side, id, iri, label }: {
    side: 'Subject' | 'Object';
    id: string;
    iri: string;
    label: string;
}) {
    const headingId = useId();
    const { data: href, isPending, isError, refetch } = useOlsTerm(id, iri);
    const [frameVersion, setFrameVersion] = useState(0);

    return (
        <section aria-labelledby={headingId}
            className="flex min-w-0 flex-col overflow-hidden rounded border border-gray-300 bg-white">
            <div className="shrink-0 border-b border-gray-200 p-3">
                <h2 id={headingId} className="font-semibold">{side}</h2>
                {label && <p className="break-words">{label}</p>}
                <p className="break-all text-sm text-gray-600">{id || iri || 'No term identifier provided'}</p>
                {href && (
                    <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm">
                        <a href={href} target="_blank" rel="noopener noreferrer" className="text-link-default underline">
                            Open {side.toLowerCase()} in OLS in a new tab
                        </a>
                        <button type="button" className="text-link-default underline"
                            onClick={() => setFrameVersion(version => version + 1)}>
                            Reset {side.toLowerCase()} to original term
                        </button>
                    </div>
                )}
            </div>
            {!id && !iri ? (
                <p role="status" className="p-4">No identifier is available to look up this term in OLS.</p>
            ) : isPending ? (
                <p role="status" className="p-4">Looking up {side.toLowerCase()} in OLS…</p>
            ) : isError ? (
                <div role="alert" className="p-4">
                    <p>Could not reach OLS to look up this term.</p>
                    <button type="button" className="mt-2 text-link-default underline" onClick={() => void refetch()}>
                        Retry {side.toLowerCase()} lookup
                    </button>
                </div>
            ) : !href ? (
                <p role="status" className="p-4">This term was not found in OLS. Its mapping details are shown above.</p>
            ) : (
                <iframe key={`${href}-${frameVersion}`} src={href} title={`${side} in OLS`}
                    className="min-h-[28rem] w-full flex-1 border-0"
                    referrerPolicy="no-referrer"
                    sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-popups-to-escape-sandbox allow-downloads" />
            )}
        </section>
    );
}

/** Mount the live OLS pages only when requested, leaving the current results and filters intact. */
export function CompareTermsButton({ mapping, compact = false }: { mapping: Mapping; compact?: boolean }) {
    const [open, setOpen] = useState(false);
    const titleId = useId();
    const openComparison = (event: MouseEvent<HTMLButtonElement>) => {
        event.stopPropagation();
        setOpen(true);
    };
    return (
        <>
            {compact ? (
                <Tooltip title="Compare terms in OLS">
                    <IconButton size="small" aria-label="Compare terms in OLS" onClick={openComparison}>
                        <ArrowsRightLeftIcon className="h-5 w-5" aria-hidden="true" />
                    </IconButton>
                </Tooltip>
            ) : (
                <button type="button" className="button-primary inline-flex items-center gap-2 text-base font-bold px-4 py-1"
                    onClick={openComparison}>
                    <ArrowsRightLeftIcon className="h-5 w-5" aria-hidden="true" />
                    Compare terms in OLS
                </button>
            )}
            {open && (
                <Dialog fullScreen open onClose={() => setOpen(false)} aria-labelledby={titleId}>
                    <div className="flex h-full flex-col bg-gray-50">
                        <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-gray-200 bg-white px-4 py-3">
                            <div className="min-w-0">
                                <h1 id={titleId} className="text-xl font-bold">Compare terms in OLS</h1>
                                <p className="break-all text-sm text-gray-600">
                                    Mapping: {mapping.predicateModifier && <strong>{mapping.predicateModifier} </strong>}
                                    {mapping.predicateLabel || mapping.predicateId || mapping.predicateIri}
                                </p>
                            </div>
                            <button type="button" className="button-secondary inline-flex items-center gap-2 px-3 py-1"
                                onClick={() => setOpen(false)}>
                                <XMarkIcon className="h-5 w-5" aria-hidden="true" /> Close comparison
                            </button>
                        </div>
                        <p className="shrink-0 px-4 py-2 text-sm text-gray-600">
                            Browse each term independently. If OLS does not load here, use the links to open it in a new tab.
                        </p>
                        <div className="grid min-h-0 flex-1 auto-rows-[minmax(min-content,1fr)] grid-cols-1 gap-3 overflow-auto px-4 pb-4 md:grid-cols-2">
                            <OlsTermPane side="Subject" id={mapping.subjectId} iri={mapping.subjectIri} label={mapping.subjectLabel} />
                            <OlsTermPane side="Object" id={mapping.objectId} iri={mapping.objectIri} label={mapping.objectLabel} />
                        </div>
                    </div>
                </Dialog>
            )}
        </>
    );
}
