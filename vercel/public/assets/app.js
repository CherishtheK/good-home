const search = document.querySelector('#search');
const cards = document.querySelector('#cards');
const status = document.querySelector('#status');
const more = document.querySelector('#more');
const dialog = document.querySelector('#draft');
const application = document.querySelector('#application');
const pdfStatus = document.querySelector('#pdf-status');
const seen = new Set();
let dogs = [];
let controller;

function element(tag, text) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  return node;
}

function openDraft(name = '') {
  application.reset();
  application.elements.dog.value = name;
  pdfStatus.textContent = '';
  dialog.showModal();
}

function card(dog) {
  const node = element('article');
  node.className = 'card';
  const image = element('img');
  image.src = dog.photo_url;
  image.alt = dog.name;
  image.loading = 'lazy';
  const copy = element('div');
  copy.className = 'card-copy';
  copy.append(element('h3', dog.name), element('p', [dog.city, dog.age, dog.organization].filter(Boolean).join(' · ')));
  if (dog.description) copy.append(element('p', dog.description));
  const link = element('a', 'Original listing ↗');
  link.href = dog.listing_url;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  copy.append(link);
  if (dog.source_note) copy.append(element('p', dog.source_note));
  if (dog.oakland) {
    const button = element('button', 'Prepare application');
    button.type = 'button';
    button.className = 'secondary';
    button.addEventListener('click', () => openDraft(dog.name));
    copy.append(button);
  }
  node.append(image, copy);
  return node;
}

function appendDogs() {
  const remaining = dogs.filter(dog => !seen.has(dog.id));
  // Alternate shelters in the first page so adopters see both sources when available.
  const groups = Map.groupBy ? Map.groupBy(remaining, dog => dog.organization) : new Map();
  if (!Map.groupBy) {
    for (const dog of remaining) {
      if (!groups.has(dog.organization)) groups.set(dog.organization, []);
      groups.get(dog.organization).push(dog);
    }
  }
  const selections = [];
  while (selections.length < 6 && groups.size) {
    for (const [shelter, group] of groups) {
      selections.push(group.shift());
      if (!group.length) groups.delete(shelter);
      if (selections.length === 6) break;
    }
  }
  for (const dog of selections) {
    seen.add(dog.id);
    cards.append(card(dog));
  }
  more.hidden = remaining.length <= selections.length;
}

async function findDogs() {
  controller?.abort();
  const current = new AbortController();
  controller = current;
  status.textContent = 'Loading shelter listings…';
  cards.replaceChildren();
  seen.clear();
  more.hidden = true;
  try {
    const query = new URLSearchParams(new FormData(search));
    const response = await fetch('/api/dogs?' + query, {signal: current.signal});
    const data = await response.json();
    if (!response.ok) throw Error(data.error || 'Search is temporarily unavailable.');
    dogs = data.dogs;
    status.textContent = dogs.length
      ? `${dogs.length} matches · ${data.summary}`
      : 'No dogs matched these preferences. Try widening the radius or removing a filter.';
    appendDogs();
  } catch (error) {
    if (!current.signal.aborted) status.textContent = error.message;
  }
}

search.addEventListener('submit', event => {
  event.preventDefault();
  findDogs();
});
more.addEventListener('click', appendDogs);
document.querySelector('#open-draft').addEventListener('click', () => openDraft());
document.querySelector('#close-draft').addEventListener('click', () => dialog.close());
application.addEventListener('submit', async event => {
  event.preventDefault();
  const button = application.querySelector('button[type="submit"]');
  button.disabled = true;
  pdfStatus.textContent = 'Preparing your PDF…';
  try {
    const response = await fetch('/api/application', {method:'POST', body:new FormData(application)});
    if (!response.ok) {
      const data = await response.json();
      throw Error(data.error || 'The PDF could not be generated.');
    }
    const address = URL.createObjectURL(await response.blob());
    const link = element('a');
    link.href = address;
    link.download = 'oakland-adoption-draft.pdf';
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(address), 30000);
    pdfStatus.textContent = 'PDF downloaded. Review the form before sharing it with the shelter.';
  } catch(error) {
    pdfStatus.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
findDogs();
