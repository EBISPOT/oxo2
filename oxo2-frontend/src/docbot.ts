// Embedded OxO leaves chat to its host app. Comparing Window references is safe across origins;
// do not read the parent document or location. Keep the widget outside React so navigation and
// StrictMode do not recreate it or clear its conversation.
if (window.self === window.top) {
    const widget = document.createElement('docbot-modal');
    widget.setAttribute('selectedteam', 'ontology_tools');
    widget.setAttribute('backendurl', 'https://www.ebi.ac.uk/docbot/api');
    widget.setAttribute('enableselector', 'false');
    document.body.append(widget);

    const stylesheet = document.createElement('link');
    stylesheet.rel = 'stylesheet';
    stylesheet.href = 'https://docbot-64c680.gitdocs.ebi.ac.uk/dist/Chatbot-Modal.css';

    const script = document.createElement('script');
    script.type = 'module';
    script.src = 'https://docbot-64c680.gitdocs.ebi.ac.uk/Chatbot-Modal.web.js';
    document.head.append(stylesheet, script);
}
