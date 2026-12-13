const comparisonLightbox = document.getElementById('comparisonLightbox');

if (comparisonLightbox) {
  const lightboxImage = comparisonLightbox.querySelector('.comparison-lightbox-image');

  document.querySelectorAll('.comparison-image-button').forEach(button => {
    button.addEventListener('click', () => {
      const image = button.querySelector('img');
      lightboxImage.src = image.currentSrc;
      lightboxImage.alt = image.alt;
      comparisonLightbox.showModal();
    });
  });

  comparisonLightbox.querySelector('.comparison-lightbox-close').addEventListener('click', () => {
    comparisonLightbox.close();
  });

  comparisonLightbox.addEventListener('click', event => {
    if (event.target === comparisonLightbox) {
      comparisonLightbox.close();
    }
  });

  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && comparisonLightbox.open) {
      comparisonLightbox.close();
    }
  });
}
