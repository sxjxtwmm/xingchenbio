import { watchEffect, type Directive, type DirectiveBinding, type WatchStopHandle } from "vue";
import { useAuthStore } from "@/stores/auth";

type PermElement = HTMLElement & {
  _xcPermStop?: WatchStopHandle;
  _xcPermValue?: string | string[];
};

function applyVisibility(el: PermElement, perms: string | string[]) {
  const authStore = useAuthStore();
  // Read authStore.user explicitly so watchEffect re-runs when fetchMe() hydrates or updates permissions
  void authStore.user;
  const allowed = authStore.hasAnyPerm(perms);
  if (!allowed) {
    if (el.dataset.xcOrigDisplay === undefined) {
      el.dataset.xcOrigDisplay = el.style.display || "";
    }
    el.style.display = "none";
  } else if (el.dataset.xcOrigDisplay !== undefined) {
    el.style.display = el.dataset.xcOrigDisplay;
  }
}

function bindWatcher(el: PermElement, binding: DirectiveBinding<string | string[]>) {
  el._xcPermStop?.();
  el._xcPermValue = binding.value;
  el._xcPermStop = watchEffect(() => {
    applyVisibility(el, el._xcPermValue ?? binding.value);
  });
}

export const permDirective: Directive<PermElement, string | string[]> = {
  mounted(el, binding) {
    bindWatcher(el, binding);
  },
  updated(el, binding) {
    if (el._xcPermValue !== binding.value) {
      bindWatcher(el, binding);
    } else {
      applyVisibility(el, binding.value);
    }
  },
  unmounted(el) {
    el._xcPermStop?.();
    delete el._xcPermStop;
  },
};
