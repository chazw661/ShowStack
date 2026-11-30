/* Issue #240: the device page's "Set port type" range tool.
 *
 * It fills the per-port type selects of one grid (inputs or outputs) for a
 * run of ports; nothing is stored until the page is saved. A range that is
 * not inside the grid is refused with a message and changes nothing -- a
 * port is never skipped without saying so.
 *
 * Plain DOM, no jQuery: admin Media can load this before jquery.init.js.
 * Messages are built from numbers and fixed words, and set by textContent.
 */
(function () {
  'use strict';

  function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }

  function say(tool, text, isError) {
    var msg = tool.querySelector('.ss-type-range-msg');
    msg.textContent = text;
    msg.classList.toggle('error', !!isError);
  }

  function whole(input) {
    var text = (input.value || '').trim();
    return /^\d+$/.test(text) ? parseInt(text, 10) : NaN;
  }

  function apply(tool) {
    var word = tool.getAttribute('data-word');
    var noun = tool.getAttribute('data-side');
    var group = tool.closest('.inline-group');
    var selects = group ? group.querySelectorAll('select.ss-port-type') : [];
    var count = selects.length;
    var first = whole(tool.querySelector('.ss-type-from'));
    var last = whole(tool.querySelector('.ss-type-to'));
    var choice = tool.querySelector('.ss-type-value');

    if (isNaN(first) || isNaN(last)) {
      say(tool, 'Enter the first and the last port number. Nothing was set.', true);
      return;
    }
    if (first > last) {
      say(tool, 'The first port (' + first + ') is after the last (' + last + '). Nothing was set.', true);
      return;
    }
    if (first < 1 || last > count) {
      say(tool, word + ' ' + first + '–' + last + ' is outside this device: it has '
          + plural(count, noun) + ' (' + word + ' 1–' + count + '). Nothing was set.', true);
      return;
    }
    for (var i = first; i <= last; i++) {
      var select = selects[i - 1];
      select.value = choice.value;
      select.dispatchEvent(new Event('change', { bubbles: true }));
    }
    var label = choice.options[choice.selectedIndex].textContent;
    say(tool, word + ' ' + (first === last ? first : first + '–' + last) + ' set to ' + label
        + '. Save to keep it.', false);
  }

  function bind() {
    Array.prototype.forEach.call(document.querySelectorAll('.ss-type-range'), function (tool) {
      if (tool.dataset.bound) return;
      tool.dataset.bound = '1';
      tool.querySelector('.ss-type-set').addEventListener('click', function () { apply(tool); });
      // Enter in a number box must not submit the whole device form.
      Array.prototype.forEach.call(tool.querySelectorAll('input'), function (input) {
        input.addEventListener('keydown', function (e) {
          if (e.key === 'Enter') { e.preventDefault(); apply(tool); }
        });
      });
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bind);
  } else {
    bind();
  }
})();
