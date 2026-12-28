// Made from the user's design "Luna in use" (D115). Left, top, width and height in atlas.webp, and where it belongs: from the
// middle of her face to its left side, and from the top of the helmet. The names end with the part: l is the left eye, a the
// left brow, m the mouth, s the blush. The other side is the same piece mirrored, so that she looks straight at you, except
// for the few with a piece of their own (q and b).
export type Piece = readonly [left: number, top: number, width: number, height: number, x: number, y: number]
export const PIECES: Record<string, Piece> = {
  confusedl: [0, 0, 260, 208, -352, 416],
  hearingl: [263, 0, 267, 207, -357, 420],
  playfull: [771, 0, 269, 202, -353, 421],
  speakingl: [0, 211, 263, 193, -356, 408],
  readyl: [505, 211, 277, 190, -344, 446],
  thinkingq: [0, 407, 178, 179, 96, 411],
  thinkingl: [181, 407, 194, 176, -279, 449],
  probleml: [378, 407, 250, 164, -347, 452],
  laughl: [1093, 407, 247, 122, -351, 445],
  laughm: [0, 589, 153, 116, -89, 619],
  speakingm: [156, 589, 163, 114, -87, 621],
  warml: [322, 589, 254, 111, -356, 470],
  playfulq: [579, 589, 211, 108, 90, 469],
  restl: [793, 589, 225, 99, -337, 512],
  problema: [1230, 589, 168, 94, -297, 355],
  thinkinga: [162, 708, 166, 86, -300, 360],
  confusedm: [331, 708, 78, 80, -35, 646],
  readys: [412, 708, 686, 75, -372, 605],
  hearingm: [1101, 708, 73, 70, -36, 651],
  playfulm: [1177, 708, 144, 63, -78, 648],
  readym: [0, 803, 139, 62, -55, 651],
  warmm: [142, 803, 144, 62, -83, 647],
  warms: [289, 803, 600, 62, -324, 600],
  restm: [892, 803, 138, 61, -79, 654],
  problemm: [1033, 803, 114, 52, -61, 649],
  readya: [1150, 803, 172, 50, -283, 358],
  thinkingb: [558, 868, 137, 44, 114, 328],
  confuseda: [698, 868, 145, 43, -287, 341],
  hearinga: [846, 868, 156, 42, -291, 343],
  thinkingm: [1005, 868, 103, 42, -43, 661],
  playfula: [1111, 868, 155, 40, -283, 345],
  speakinga: [0, 920, 148, 36, -287, 335],
}

/** Left, top, width and height in fx.webp. */
export const SIGNS = {
  ticks: [0, 0, 144, 138],
  dots: [144, 0, 162, 72],
  ask: [306, 0, 102, 144],
  spark: [408, 0, 126, 129],
  heart: [534, 0, 156, 144],
} as const satisfies Record<string, readonly [number, number, number, number]>
