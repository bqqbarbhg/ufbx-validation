import htm from "./external/htm.module.js"
import { createState, h, render, immutable } from "./external/kaiku.min.js"

const html = htm.bind(h)

const state = createState({
    sourceFiles: {},
    filter: [],
})

function SourceRow({slug}) {
    const row = state.sourceFiles[slug]
    return html`
        <tr>
            <td>${slug}</td>
        </table>
    `
}

function SourceTable() {
    return html`
        <table>
            ${state.filter.map(slug => html`<${SourceRow} slug=${slug} />`)}
        </table>
    `
}

function Top() {
    return html`<${SourceTable}/>`
}

async function updateSourceFiles() {
    const r = await fetch("/api/source-files")
    const json = await r.json()
    const sourceFiles = Object.fromEntries(json.map(src => [src.slug, src]))
    const filter = Object.keys(sourceFiles)
    state.sourceFiles = immutable(sourceFiles)
    state.filter = immutable(filter)
}

updateSourceFiles()

const root = document.querySelector("#root")
render(html`<${Top}/>`, root)
