import htm from "./external/htm.module.js"
import { createState, h, render, immutable } from "./external/kaiku.min.js"

const html = htm.bind(h)

const state = createState({
    sourceFiles: {},
    filter: [],
    stages: [],
})

function SourceRow({slug}) {
    const row = state.sourceFiles[slug]
    return html`
        <tr>
            <td>${slug}</td>
            ${state.stages.map(stage => {
                if (!row.snapshots.includes(stage.name)) {
                    return html`
                        <td>
                            <div class="snapshot-placeholder" />
                        </td>
                    `
                }
                const key = `${slug}/${stage.name}`
                return html`
                    <td>
                        <a href=${"/api/snapshot/" + key}>
                            <img class="snapshot" src=${"/api/thumbnail/" + key} alt=${slug + " " + stage.name} />
                        </a>
                    </td>
                `
            })}
        </tr>
    `
}

function SourceTable() {
    return html`
        <table>
            <tr>
                <th>Case</th>
                ${state.stages.map(stage => html`<th>${stage.name}</th>`)}
            </tr>
            ${state.filter.map(slug => html`<${SourceRow} slug=${slug} />`)}
        </table>
    `
}

function Top() {
    return html`<${SourceTable}/>`
}

async function updateSourceFiles() {
    const stagesRequest = await fetch("/api/stages")
    const stagesJson = await stagesRequest.json()
    const stages = stagesJson.filter(s => !s.hidden)

    const sourceFilesRequest = await fetch("/api/source-files")
    const sourceFilesJson = await sourceFilesRequest.json()
    const sourceFiles = Object.fromEntries(sourceFilesJson.map(src => [src.slug, src]))
    const filter = Object.keys(sourceFiles)
    filter.sort()

    state.sourceFiles = immutable(sourceFiles)
    state.filter = immutable(filter)
    state.stages = immutable(stages)
}

updateSourceFiles()

const root = document.querySelector("#root")
render(html`<${Top}/>`, root)
