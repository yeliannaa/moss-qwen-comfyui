// Pure helpers: callers explicitly decide whether to display or copy the hint.
// They never modify the user's prompt or submit any image.
export function poseReferenceHint(referenceIndex) {
  if (referenceIndex !== 2 && referenceIndex !== 3) {
    throw new TypeError('pose reference must be image 2 or 3');
  }
  return `将图片1中人物的姿势调整为图片${referenceIndex}的姿势，参考躯干朝向、头部角度和双手双脚的位置；保留图片1人物的身份、发型和服装，让衣服随新动作自然变化，不保留图片1的原姿势。`;
}

export function hasPosePreservationConflict(prompt) {
  if (typeof prompt !== 'string') return false;
  return /(?:保持|保留|维持|锁定)[^。；\n]{0,20}姿势[^。；\n]{0,10}(?:不变|一致|原样)|(?:不要|不能|不得)[^。；\n]{0,8}(?:改变|修改|变动)[^。；\n]{0,8}(?:姿势|动作)|(?:姿势|动作)[^。；\n]{0,8}(?:不变|原样|保持)/.test(prompt);
}
