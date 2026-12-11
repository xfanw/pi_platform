"use strict";

// 10 chars with upper, lower, digit and symbol so it is never numeric-only or a common password
function generate_password_string() {
    const sets = ["ABCDEFGHJKLMNPQRSTUVWXYZ", "abcdefghijkmnopqrstuvwxyz", "23456789", "!@#$%&*?"];
    const random_int = (max) => {
        const buffer = new Uint32Array(1);
        const limit = Math.floor(4294967296 / max) * max;
        do {
            crypto.getRandomValues(buffer);
        } while (buffer[0] >= limit);
        return buffer[0] % max;
    };
    const chars = sets.map((set) => set[random_int(set.length)]);
    const all = sets.join("");
    while (chars.length < 10) {
        chars.push(all[random_int(all.length)]);
    }
    for (let i = chars.length - 1; i > 0; i--) {
        const j = random_int(i + 1);
        [chars[i], chars[j]] = [chars[j], chars[i]];
    }
    return chars.join("");
}
