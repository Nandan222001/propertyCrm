/**
 * The thin yellow (orange on the print) khesara / parcel boundary lines of the Real Life City Plot Layout, in the same
 * coordinate space as plotLayout.js (feet, z grows downwards). Each entry is one polyline of [x, z] points.
 *
 * Traced from a photo of the printed layout and fitted to the plot coordinates (about 3-5 ft accurate). Only the
 * part of the drawing that the photo shows is traced, so plots 1-29 and the far north-east have none yet.
 */
export const PLOT_KHESARA_LINES = [
  [[597.2, 179.0], [576.6, 179.3]],
  [[608.4, 223.2], [563.3, 226.9], [556.9, 241.5]],
  [[599.7, 287.5], [583.4, 293.4], [590.2, 342.3]],
  [[515.5, 236.1], [516.5, 277.7], [423.5, 282.2]],
  [[410.5, 131.3], [425.7, 221.8]],
  [[443.1, 226.9], [427.2, 279.4], [419.0, 318.0]],
  [[425.7, 221.8], [370.7, 239.6], [359.8, 241.0], [310.3, 257.8], [203.5, 289.0]],
  [[549.1, 328.4], [489.0, 335.6], [477.7, 373.0]],
  [[418.9, 315.3], [422.1, 375.5]],
  [[418.9, 315.3], [390.7, 316.3]],
  [[423.2, 376.5], [417.1, 392.1], [419.1, 430.4]],
  [[423.2, 376.5], [352.3, 418.4]],
  [[341.1, 412.3], [350.6, 418.5]],
  [[341.1, 412.3], [348.9, 435.2]],
  [[363.1, 474.8], [336.3, 504.0], [295.4, 534.5]],
  [[368.0, 239.6], [380.8, 311.1], [393.4, 376.7]],
  [[358.9, 312.4], [302.6, 322.8]],
  [[302.6, 322.8], [307.3, 352.7], [317.4, 377.3], [342.2, 412.3]],
  [[330.0, 368.5], [236.6, 389.4]],
  [[265.4, 152.2], [276.9, 222.2]],
];

export default PLOT_KHESARA_LINES;
