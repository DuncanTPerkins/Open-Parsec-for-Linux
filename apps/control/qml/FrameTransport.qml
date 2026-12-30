import QtQuick

Caption {
    required property var screenData
    readonly property var feed: live.feeds[screenData.number] || {}
    readonly property bool streaming: live.online && live.guests.some(g =>
        g.connected && (screenData.number === 0 || (g.owner && Boolean(live.feeds[0].secondary))))
    // The portal can negotiate DMA-BUF before an encoder has tried to import it.
    // Only the worker can confirm the path that reached the encoder.
    readonly property string transport: streaming ? (feed.frame_transport || "") : ""
    readonly property string source: live.portal && s.sharing ? (screenData.sourceMemory || "") : ""
    visible: streaming || source.length > 0
    compact: true
    font.bold: transport === "dma-buf"
    color: transport === "dma-buf" ? c.ok : c.dim
    text: transport === "dma-buf" ? t("DMA-BUF active") :
          transport === "system-memory" ? t("DMA-BUF off · System memory") :
          streaming ? t("frame_transport" in feed ? "Checking DMA-BUF…" : "DMA-BUF status unavailable") :
          source === "dma-buf" ? t("DMA-BUF available · Idle") :
          source === "system-memory" ? t("System memory · Idle") : ""
}
