// Algorithmes natifs d'Atlas, exposés à Python via nanobind.
// Chaque fonction a un équivalent numpy dans atlas/native.py (même signature, même résultat).
#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>

#include <array>
#include <cmath>
#include <cstdint>
#include <unordered_map>
#include <vector>

namespace nb = nanobind;

using VertsIn = nb::ndarray<const double, nb::shape<-1, 3>, nb::c_contig, nb::device::cpu>;
using FacesIn = nb::ndarray<const int64_t, nb::shape<-1, 3>, nb::c_contig, nb::device::cpu>;

namespace {

struct KeyHash {
    size_t operator()(const std::array<int64_t, 3>& k) const noexcept {
        uint64_t h = 1469598103934665603ull;
        for (int64_t v : k) { h ^= static_cast<uint64_t>(v); h *= 1099511628211ull; }
        return static_cast<size_t>(h);
    }
};

template <typename T>
nb::ndarray<nb::numpy, T, nb::shape<-1, 3>> to_numpy(std::vector<T>&& data) {
    auto* heap = new std::vector<T>(std::move(data));
    nb::capsule owner(heap, [](void* p) noexcept { delete static_cast<std::vector<T>*>(p); });
    return nb::ndarray<nb::numpy, T, nb::shape<-1, 3>>(heap->data(), {heap->size() / 3, 3}, owner);
}

}  // namespace

// Fusionne les sommets à moins de `tol` (grille), supprime les triangles dégénérés.
// Linéaire en temps (table de hachage), contre O(n log n) pour la version numpy.
nb::tuple weld_vertices(VertsIn v, FacesIn f, double tol) {
    const size_t nv = v.shape(0), nf = f.shape(0);
    const double inv = 1.0 / tol;
    std::unordered_map<std::array<int64_t, 3>, int64_t, KeyHash> index;
    index.reserve(nv);
    std::vector<int64_t> remap(nv);
    std::vector<double> out_v;
    out_v.reserve(nv * 3);
    for (size_t i = 0; i < nv; ++i) {
        std::array<int64_t, 3> key{std::llround(v(i, 0) * inv), std::llround(v(i, 1) * inv),
                                   std::llround(v(i, 2) * inv)};
        auto [it, inserted] = index.try_emplace(key, static_cast<int64_t>(out_v.size() / 3));
        if (inserted) { out_v.push_back(v(i, 0)); out_v.push_back(v(i, 1)); out_v.push_back(v(i, 2)); }
        remap[i] = it->second;
    }
    std::vector<int64_t> out_f;
    out_f.reserve(nf * 3);
    for (size_t j = 0; j < nf; ++j) {
        int64_t a = remap[f(j, 0)], b = remap[f(j, 1)], c = remap[f(j, 2)];
        if (a != b && b != c && a != c) { out_f.push_back(a); out_f.push_back(b); out_f.push_back(c); }
    }
    return nb::make_tuple(to_numpy(std::move(out_v)), to_numpy(std::move(out_f)));
}

NB_MODULE(atlas_native, m) {
    m.doc() = "Algorithmes natifs d'Atlas";
    m.def("weld_vertices", &weld_vertices, nb::arg("vertices"), nb::arg("faces"), nb::arg("tol") = 1e-6);
}
