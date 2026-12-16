/** @odoo-module **/

import { registry } from "@web/core/registry";

function playTone(type) {
    try {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) return;
        const ctx = new AudioCtx();
        const now = ctx.currentTime;

        if (type === "success") {
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = "sine";
            osc.frequency.setValueAtTime(880, now);
            osc.frequency.setValueAtTime(1174.66, now + 0.08);
            gain.gain.setValueAtTime(0.25, now);
            gain.gain.exponentialRampToValueAtTime(0.001, now + 0.22);
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.start(now);
            osc.stop(now + 0.23);
        } else if (type === "error") {
            [0, 0.16].forEach((offset) => {
                const osc = ctx.createOscillator();
                const gain = ctx.createGain();
                osc.type = "sawtooth";
                osc.frequency.setValueAtTime(220, now + offset);
                gain.gain.setValueAtTime(0.3, now + offset);
                gain.gain.exponentialRampToValueAtTime(0.001, now + offset + 0.13);
                osc.connect(gain);
                gain.connect(ctx.destination);
                osc.start(now + offset);
                osc.stop(now + offset + 0.14);
            });
        }
    } catch (_e) {
        // Ignorar si el navegador bloquea audio sin interacción previa
    }
}

const prePutawaySoundService = {
    start() {
        const observer = new MutationObserver((mutations) => {
            for (const m of mutations) {
                for (const node of m.addedNodes) {
                    if (!(node instanceof HTMLElement)) continue;
                    // Detectar modales de advertencia/error en pantalla PDA
                    if (
                        node.classList.contains("o_dialog") &&
                        document.querySelector(".o_pre_putaway_pda_form")
                    ) {
                        playTone("error");
                    }
                    // Detectar notificaciones de confirmación en pantalla PDA
                    if (
                        node.classList.contains("o_notification") &&
                        document.querySelector(".o_pre_putaway_pda_form")
                    ) {
                        if (node.classList.contains("border-success")) {
                            playTone("success");
                        } else if (node.classList.contains("border-danger") || node.classList.contains("border-warning")) {
                            playTone("error");
                        }
                    }
                }
            }
        });
        observer.observe(document.body, { childList: true, subtree: true });
    },
};

registry.category("services").add("pre_putaway_sound", prePutawaySoundService);
