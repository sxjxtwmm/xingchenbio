import type { Directive, DirectiveBinding } from "vue";
import { useAuthStore } from "@/stores/auth";

function updateElementVisibility(el: HTMLElement, binding: DirectiveBinding<string | string[]>) {
  const authStore = useAuthStore();
  const allowed = authStore.hasAnyPerm(binding.value);
  if (!allowed) {
    if (el.dataset.xcOrigDisplay === undefined) {
      el.dataset.xcOrigDisplay = el.style.display || "";
    }
    el.style.display = "none";
  } else if (el.dataset.xcOrigDisplay !== undefined) {
    el.style.display = el.dataset.xcOrigDisplay;
  }
}

export const permDirective: Directive<HTMLElement, string | string[]> = {
  mounted(el, binding) {
    updateElementVisibility(el, binding);
  },
  updated(el, binding) {
    updateElementVisibility(el, binding);
  },
};
