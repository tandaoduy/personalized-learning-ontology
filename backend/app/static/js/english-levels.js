/* Bậc tiếng Anh được công nhận tín chỉ khi đã đạt bậc cao hơn (vd. đạt B1.2 thì B1.1 vẫn được +4 TC).
   Phải khớp ENGLISH_LEVEL_CHAINS trong backend/app/services/recommendation/constants.py (có test kiểm tra). */
window.EnglishLevels = (function () {
    const CHAINS = [
        ["FLS310", "FLS312", "FLS313", "FLS314", "FLS315"],
        ["ENL6025", "ENL6031", "ENL6010", "ENL6013"],
    ];
    function creditedCodes(passedCodes) {
        const passed = new Set(passedCodes.map(code => String(code || "").trim().toUpperCase()));
        return CHAINS.flatMap(chain => {
            const highest = chain.reduce((top, code, i) => (passed.has(code) ? i : top), -1);
            return chain.slice(0, Math.max(highest, 0)).filter(code => !passed.has(code));
        });
    }
    // creditsOf(code) trả về tín chỉ; isExcluded(code) = học phần không tính tích lũy.
    function creditedCredits(passedCodes, creditsOf, isExcluded) {
        return creditedCodes(passedCodes)
            .filter(code => !isExcluded(code))
            .reduce((sum, code) => sum + (Number(creditsOf(code)) || 0), 0);
    }
    return { CHAINS, creditedCodes, creditedCredits };
})();
